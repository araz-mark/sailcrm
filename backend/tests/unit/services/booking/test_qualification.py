"""Triage is a pure function of the answers, so it can be pinned exactly.

The tags end up on a lead staff filter and sort by, and the priority decides
whether anybody looks at the appointment today. Both are asserted rule by rule:
a change to the table must change a test, never a live lead silently.
"""

import pytest

from backend.services.booking.src.domain import qualification

# A benign services answer: without one every case would also match the
# ``needs_guidance`` rule, which is a medium signal and would mask the LOW cases.
SERVICES = {"services_required": ["personal-tax-returns"]}


@pytest.mark.parametrize(
    ("answers", "tag", "priority"),
    [
        ({"meeting_objective": "appoint"}, "ready_to_proceed", qualification.HIGH),
        ({"meeting_objective": "switch"}, "switching_accountant", qualification.HIGH),
        (
            {"current_accountant_status": "yes-considering-change"},
            "switching_accountant",
            qualification.HIGH,
        ),
        ({"meeting_objective": "technical-advice"}, "technical_advice", qualification.MEDIUM),
        ({"meeting_objective": "specific-work"}, "technical_advice", qualification.MEDIUM),
        ({"meeting_objective": "fees"}, "pricing_inquiry", qualification.LOW),
        ({"pricing_review_status": "quote-received"}, "comparing_quotes", qualification.MEDIUM),
        ({"meeting_objective": "understand-services"}, "exploring_services", qualification.LOW),
        ({"current_accountant_status": "no-first-time"}, "first_time_seeker", qualification.MEDIUM),
    ],
)
def test_every_rule_fires_on_its_own_answer(
    answers: dict, tag: str, priority: str
) -> None:
    result = qualification.classify({**answers, **SERVICES})

    assert tag in result["tags"]
    assert result["priority"] == priority


def test_no_signal_at_all_is_still_worth_a_look() -> None:
    result = qualification.classify({})

    assert result["priority"] == qualification.MEDIUM
    # Nothing ticked is its own signal: they know something is wrong but cannot
    # name it, which is what the call is for.
    assert result["tags"] == ["needs_guidance"]


def test_unsure_services_needs_guidance() -> None:
    result = qualification.classify({"services_required": ["unsure"]})

    assert "needs_guidance" in result["tags"]


def test_a_practice_services_answer_is_read_too() -> None:
    # ``gp-practice`` words the question ``practice_services``; reading only
    # ``services_required`` would tag every practice booking as unsure.
    result = qualification.classify({"practice_services": ["annual-accounts"]})

    assert "needs_guidance" not in result["tags"]


def test_urgency_promotes_a_high_lead_to_ready_to_proceed() -> None:
    result = qualification.classify(
        {"meeting_objective": "switch", "engagement_timeframe": "asap", **SERVICES}
    )

    assert result["priority"] == qualification.HIGH
    assert "ready_to_proceed" in result["tags"]


def test_urgency_never_invents_a_high_priority() -> None:
    result = qualification.classify(
        {"meeting_objective": "fees", "engagement_timeframe": "asap", **SERVICES}
    )

    assert result["priority"] == qualification.LOW
    assert "ready_to_proceed" not in result["tags"]


def test_one_signal_is_tagged_once() -> None:
    result = qualification.classify(
        {
            "meeting_objective": "switch",
            "current_accountant_status": "yes-considering-change",
            **SERVICES,
        }
    )

    assert result["tags"].count("switching_accountant") == 1


def test_the_result_records_the_signals_it_fired_on() -> None:
    result = qualification.classify(
        {"meeting_objective": "appoint", "engagement_timeframe": "next-week", **SERVICES}
    )

    assert result["version"] == 1
    assert "meeting_objective=appoint" in result["rules"]
    assert result["signals"]["meeting_objective"] == ["appoint"]


def test_lead_tags_are_prefixed_and_deduplicated() -> None:
    tags = qualification.lead_tags({"tags": ["ready_to_proceed", "ready_to_proceed", "fees"]})

    assert tags == ["booking:ready_to_proceed", "booking:fees"]


def test_lead_tags_are_capped() -> None:
    tags = qualification.lead_tags({"tags": [f"tag{index}" for index in range(20)]})

    assert len(tags) == qualification.MAX_LEAD_TAGS


def test_outranks_knows_the_order() -> None:
    assert qualification.outranks(qualification.LOW, qualification.HIGH) is True
    assert qualification.outranks(qualification.MEDIUM, qualification.HIGH) is True
    assert qualification.outranks(qualification.HIGH, qualification.MEDIUM) is False
    # A re-classification of equal weight must not rewrite the lead's priority.
    assert qualification.outranks(qualification.HIGH, qualification.HIGH) is False

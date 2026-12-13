"""The server reads ``booking_form.json`` the same way the browser does.

Every case here is a rule the wizard relies on: an option that is withdrawn by
an earlier answer must not be storable, an exclusive choice cannot be combined,
free text only belongs to the ``other`` option it explains, and a profession
change must not carry the previous section's answers forward.
"""

import pytest

from backend.libs.common.exceptions import ErrorCode, ValidationException
from backend.services.booking.src.domain import questionnaire

# A complete, valid answer set for one medical profession: used as the base for
# the negative cases so each test changes exactly one thing.
COMPLETE = {
    "current_accountant_status": "yes-considering-change",
    "enquiry_motivation": ["circumstances-changed", "tax-efficiency"],
    "pricing_review_status": "will-review",
    "meeting_objective": "switch",
    "engagement_timeframe": "next-month",
    "services_required": ["self-assessment", "type1-certificates"],
}


def test_a_complete_answer_set_survives_unchanged() -> None:
    answers = questionnaire.validate("gp-partner", COMPLETE)

    # A single-select is stored as a one-element list, so ``answers`` has one
    # shape whatever the widget was.
    assert answers["current_accountant_status"] == ["yes-considering-change"]
    assert answers["enquiry_motivation"] == ["circumstances-changed", "tax-efficiency"]
    assert answers["services_required"] == ["self-assessment", "type1-certificates"]


def test_an_empty_answer_set_is_valid_because_nothing_is_required() -> None:
    assert questionnaire.validate("dental-practice", {}) == {}


def test_unknown_question_ids_are_dropped() -> None:
    answers = questionnaire.validate("gp-partner", {"not_a_question": "hello"})

    assert answers == {}


def test_an_option_outside_the_allowlist_is_rejected() -> None:
    with pytest.raises(ValidationException) as raised:
        questionnaire.validate(
            "gp-partner", {"current_accountant_status": "yes-changing"}
        )

    assert raised.value.error_code == ErrorCode.INVALID_VALUE
    assert raised.value.field == "current_accountant_status"


def test_a_lenient_save_drops_an_unknown_option_instead_of_failing() -> None:
    answers = questionnaire.normalise(
        "gp-partner",
        {"current_accountant_status": "yes-changing", "meeting_objective": "switch"},
        strict=False,
    )

    assert "current_accountant_status" not in answers
    assert answers["meeting_objective"] == ["switch"]


def test_a_single_select_cannot_carry_two_values() -> None:
    with pytest.raises(ValidationException) as raised:
        questionnaire.validate(
            "gp-partner", {"meeting_objective": ["switch", "fees"]}
        )

    assert raised.value.field == "meeting_objective"


def test_an_exclusive_option_cannot_be_combined() -> None:
    with pytest.raises(ValidationException) as raised:
        questionnaire.validate(
            "gp-partner", {"services_required": ["unsure", "personal-tax-returns"]}
        )

    assert raised.value.field == "services_required"


def test_a_lenient_save_keeps_only_the_exclusive_option() -> None:
    answers = questionnaire.normalise(
        "gp-partner",
        {"services_required": ["personal-tax-returns", "unsure"]},
        strict=False,
    )

    assert answers["services_required"] == ["unsure"]


def test_other_text_is_stored_only_when_the_other_option_is_chosen() -> None:
    kept = questionnaire.validate(
        "gp-partner",
        {"enquiry_motivation": ["other"], "enquiry_motivation_other": "  Retiring soon "},
    )
    dropped = questionnaire.validate(
        "gp-partner",
        {"enquiry_motivation": ["comparing"], "enquiry_motivation_other": "Retiring soon"},
    )

    assert kept["enquiry_motivation_other"] == "Retiring soon"
    # The note explains the ``other`` tick; without it there is nothing to store.
    assert "enquiry_motivation_other" not in dropped


def test_the_legacy_double_underscore_spelling_is_read_and_rewritten() -> None:
    answers = questionnaire.validate(
        "gp-partner",
        {"enquiry_motivation": ["other"], "enquiry_motivation__other": "Planning to sell"},
    )

    assert answers["enquiry_motivation_other"] == "Planning to sell"
    assert "enquiry_motivation__other" not in answers


def test_an_option_withdrawn_by_hide_if_cannot_be_stored() -> None:
    answers = questionnaire.validate(
        "gp-partner",
        {
            # ``not-enough-advice`` is withdrawn once the visitor says they are
            # self-managed: the question contradicts the answer before it.
            "current_accountant_status": "no-self-managed",
            "enquiry_motivation": ["not-enough-advice", "comparing"],
        },
    )

    assert answers["enquiry_motivation"] == ["comparing"]


def test_a_conditional_question_is_stored_only_when_it_is_visible() -> None:
    hidden = questionnaire.validate(
        "salaried-gp",
        {"type2_pension_forms": "yes", "pension_years_outstanding": "3"},
    )
    shown = questionnaire.validate(
        "salaried-gp",
        {"type2_pension_forms": "outstanding-years", "pension_years_outstanding": "3"},
    )

    assert "pension_years_outstanding" not in hidden
    assert shown["pension_years_outstanding"] == "3"


def test_a_profession_change_prunes_the_previous_section() -> None:
    answers = questionnaire.normalise(
        "dental-practice",
        {
            # From a medical section: no dental form may contain these.
            "services_required": ["personal-tax-returns"],
            "company_name": "Bright Smile Ltd",
            "meeting_objective": "switch",
        },
        strict=False,
    )

    assert "services_required" not in answers
    assert "company_name" not in answers
    # The universal answers are the visitor's own and survive.
    assert answers["meeting_objective"] == ["switch"]


def test_max_items_is_enforced_in_both_modes(monkeypatch) -> None:
    bank = questionnaire.Bank(
        profession="fake",
        section=None,
        questions=(
            questionnaire.Question(
                id="pick",
                label="Pick at most two",
                type="multi",
                section=questionnaire.UNIVERSAL,
                options=(
                    questionnaire.Option("a", "A"),
                    questionnaire.Option("b", "B"),
                    questionnaire.Option("c", "C"),
                ),
                max_items=2,
            ),
        ),
        replaced=(),
        by_id={},
    )
    monkeypatch.setattr(questionnaire, "bank_for", lambda profession_id: bank)

    with pytest.raises(ValidationException):
        questionnaire.validate("fake", {"pick": ["a", "b", "c"]})

    lenient = questionnaire.normalise("fake", {"pick": ["a", "b", "c"]}, strict=False)
    assert lenient["pick"] == ["a", "b"]


def test_a_number_question_is_stored_as_an_integer() -> None:
    answers = questionnaire.validate("gp-practice", {"practice_partner_count": "4"})

    assert answers["practice_partner_count"] == 4


def test_free_text_is_trimmed_and_clipped() -> None:
    answers = questionnaire.validate(
        "gp-partner", {"additional_circumstances": "  " + "a" * 3000 + "  "}
    )

    assert len(answers["additional_circumstances"]) == questionnaire.MAX_TEXT


def test_answer_rows_snapshot_the_wording_and_keep_render_order() -> None:
    source = {
        "current_accountant_status": "yes-more-support",
        "meeting_objective": "switch",
        "services_required": ["personal-tax-returns", "type2-forms"],
    }
    answers = questionnaire.validate("salaried-gp", source)
    rows = questionnaire.answer_rows("salaried-gp", answers)

    assert {row["question_id"] for row in rows} == set(source)
    assert [row["position"] for row in rows] == list(range(len(rows)))
    service_row = next(row for row in rows if row["question_id"] == "services_required")
    assert service_row["answer_type"] == "multi"
    assert service_row["section"] == "salaried-gp"
    assert service_row["question_label"]  # a snapshot, never the id
    assert service_row["answer_values"] == ["personal-tax-returns", "type2-forms"]


def test_an_unanswered_question_produces_no_row() -> None:
    rows = questionnaire.answer_rows("gp-partner", {"meeting_objective": "switch"})

    assert [row["question_id"] for row in rows] == ["meeting_objective"]

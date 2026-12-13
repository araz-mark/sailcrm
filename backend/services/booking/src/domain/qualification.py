"""Deterministic lead classification from the questionnaire answers.

The prospect never sees this (content.md §11): it exists so a booked call lands
in the pipeline already triaged — tagged with what they want and prioritised by
how ready they are — instead of as an anonymous "new" lead. Everything here is a
pure function of the stored answers, so the same booking always classifies the
same way and a re-run after a fix cannot silently disagree with history.

The rule table is ordered and additive: several signals can fire, tags are
deduplicated in rule order, and the priority is the strongest one any matched
rule names. With no signal at all the answer is ``medium`` — the same default
``leads.priority`` uses — because a confirmed appointment is worth a look even
when the visitor skipped every question.

Option values are the slugs in ``booking_form.json``; changing one there means
changing it here, which is why the rules name values explicitly rather than
matching on labels.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from backend.services.booking.src.domain.questionnaire import values_of

HIGH = "high"
MEDIUM = "medium"
LOW = "low"

_PRIORITY_RANK = {LOW: 0, MEDIUM: 1, HIGH: 2}

# What a lead tag looks like once it reaches the CRM. Prefixed so a booked call
# is distinguishable from a tag staff typed by hand.
TAG_PREFIX = "booking:"

# Cap on tags written to one lead: enough for the signals below, well under the
# point where a tag list stops being readable in the dashboard.
MAX_LEAD_TAGS = 8

# The answers that mean "booked under time pressure", used by the urgency rule.
_URGENT_TIMEFRAMES = frozenset({"asap", "next-week"})

# "What do you need help with" is asked as ``services_required`` everywhere
# except a practice's own section, which words it ``practice_services``. Both
# are read so the guidance rule is true whichever form the visitor saw.
_SERVICES_QUESTIONS = ("services_required", "practice_services")


@dataclass(frozen=True)
class Rule:
    """One signal: a tag, the weight it implies, and the answer that fires it."""

    tag: str
    priority: str
    question: str
    values: frozenset

    @property
    def id(self) -> str:
        return f"{self.question}={','.join(sorted(self.values))}"


RULES: Tuple[Rule, ...] = (
    # Readiness: somebody who wants to appoint or switch has already decided.
    Rule("ready_to_proceed", HIGH, "meeting_objective", frozenset({"appoint"})),
    Rule("switching_accountant", HIGH, "meeting_objective", frozenset({"switch"})),
    Rule(
        "switching_accountant",
        HIGH,
        "current_accountant_status",
        frozenset({"yes-considering-change"}),
    ),
    # A technical question is a real engagement, not a price comparison.
    Rule("technical_advice", MEDIUM, "meeting_objective", frozenset({"technical-advice"})),
    Rule("technical_advice", MEDIUM, "meeting_objective", frozenset({"specific-work"})),
    # Looking for a quote elsewhere is the weakest signal we can record.
    Rule("pricing_inquiry", LOW, "meeting_objective", frozenset({"fees"})),
    Rule("comparing_quotes", MEDIUM, "pricing_review_status", frozenset({"quote-received"})),
    Rule("exploring_services", LOW, "meeting_objective", frozenset({"understand-services"})),
    Rule("first_time_seeker", MEDIUM, "current_accountant_status", frozenset({"no-first-time"})),
)


def _priority_of(tags: Sequence[str], rules: Sequence[Rule]) -> str:
    """The strongest priority the matched rules name, defaulting to ``medium``."""
    priorities = [rule.priority for rule in rules if rule.tag in tags]
    if not priorities:
        return MEDIUM
    return max(priorities, key=lambda item: _PRIORITY_RANK.get(item, 0))


def classify(answers: Mapping[str, Any]) -> Dict[str, Any]:
    """Return ``{"tags": [...], "priority": ..., ...}`` for the CRM.

    The result is stored twice on purpose: verbatim in
    ``bookings.qualification`` (the audit trail of why a lead was triaged this
    way) and flattened into ``leads.tags`` / ``leads.priority`` (what staff
    filter and sort on).
    """
    selected = list(values_of(answers, "meeting_objective"))
    accountant = list(values_of(answers, "current_accountant_status"))
    services = [value for question in _SERVICES_QUESTIONS for value in values_of(answers, question)]
    timeframe = list(values_of(answers, "engagement_timeframe"))

    matched: List[Rule] = []
    seen: set = set()
    for rule in RULES:
        if rule.tag in seen:
            continue
        if any(value in rule.values for value in values_of(answers, rule.question)):
            matched.append(rule)
            seen.add(rule.tag)

    tags = [rule.tag for rule in matched]

    # "No services ticked, or explicitly unsure" is its own signal: they know
    # something is wrong and cannot name it, which needs a conversation.
    needs_guidance = not services or "unsure" in services
    if needs_guidance:
        tags.append("needs_guidance")
        matched.append(Rule("needs_guidance", MEDIUM, "services_required", frozenset({"unsure"})))

    # Urgency turns any high-intent signal into a today job. It never creates a
    # high priority on its own: a visitor in a hurry who is only comparing
    # prices is still comparing prices.
    priority = _priority_of(tags, matched)
    if any(value in _URGENT_TIMEFRAMES for value in timeframe) and priority == HIGH:
        if "ready_to_proceed" not in tags:
            tags.append("ready_to_proceed")
            matched.append(
                Rule("ready_to_proceed", HIGH, "engagement_timeframe", frozenset(_URGENT_TIMEFRAMES))
            )

    return {
        "version": 1,
        "priority": priority,
        "tags": tags,
        "rules": [rule.id for rule in matched],
        # Kept for the staff view: the raw answers the rules fired on, without
        # copying free text into a field staff cannot search.
        "signals": {
            "meeting_objective": selected,
            "current_accountant_status": accountant,
            "services_required": services,
            "engagement_timeframe": timeframe,
        },
    }


def lead_tags(qualification: Mapping[str, Any]) -> List[str]:
    """The tags as they are written to ``leads.tags``, deduplicated and capped."""
    tags: List[str] = []
    for tag in qualification.get("tags") or []:
        candidate = f"{TAG_PREFIX}{tag}"
        if candidate not in tags:
            tags.append(candidate)
    return tags[:MAX_LEAD_TAGS]


def outranks(current: str, candidate: str) -> bool:
    """True when ``candidate`` is a stronger priority than ``current``."""
    return _PRIORITY_RANK.get(candidate, 1) > _PRIORITY_RANK.get(current, 1)


__all__ = ["HIGH", "LOW", "MEDIUM", "RULES", "classify", "lead_tags", "outranks"]

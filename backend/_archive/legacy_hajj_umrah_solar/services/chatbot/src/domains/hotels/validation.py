"""Hotel checks on top of the shared validation engine."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.validation.engine import ValidationEngine
from backend.services.chatbot.src.core.validation.models import (
    ClarificationRequest,
    FieldRules,
    ValidationOutcome,
)
from backend.services.chatbot.src.domain.enums import LeadDomain
from backend.services.chatbot.src.domain.models import ChatbotQualification
from backend.services.chatbot.src.domains.hotels.schemas import (
    HOTEL_ALLOWED_FIELDS,
    HOTEL_CATEGORIES,
    ROOM_TYPES,
    SHARING_TYPES,
    CITY_DATES,
)
from backend.services.chatbot.src.domains.umrah.validation import _hotel_category

_DECLINE = frozenset(
    {
        "no",
        "none",
        "nahi",
        "nahin",
        "not staying",
        "no stay",
        "skip",
        "false",
    }
)
_ROOM_ALIASES = {
    "quint": "quint",
    "quad": "quad",
    "triple": "triple",
    "tripple": "triple",
    "double": "double",
}


def hotel_field_rules() -> FieldRules:
    """Enums and allowed keys for a Makkah or Madinah hotel inquiry."""
    return FieldRules(
        enum_fields={
            "hotel_category": HOTEL_CATEGORIES,
            "room_type": ROOM_TYPES,
            "sharing_type": SHARING_TYPES,
        },
        allowed_fields=HOTEL_ALLOWED_FIELDS,
    )


class HotelValidator:
    """City dates, a declined city, and at least one stay."""

    def __init__(self) -> None:
        self._engine = ValidationEngine(hotel_field_rules())

    def applies(self, qualification: ChatbotQualification) -> bool:
        """True once the inquiry is a hotel."""
        return qualification.lead_type == LeadDomain.HOTEL.value

    def validate(
        self,
        *,
        current_fields: dict[str, Any],
        updates: dict[str, Any],
        sub_type: str | None,
    ) -> ValidationOutcome:
        """Run the shared engine, then keep only a real stay in Makkah or Madinah."""
        del sub_type
        prepared = _normalize(updates)
        outcome = self._engine.validate(current_fields=current_fields, updates=prepared)
        _apply_declines(current_fields, outcome)
        _reject_inverted_city_dates(current_fields, outcome)
        _mark_stay(current_fields, outcome)
        return outcome


def _normalize(updates: dict[str, Any]) -> dict[str, Any]:
    prepared = dict(updates)
    if "hotel_category" in prepared:
        canonical = _hotel_category(prepared["hotel_category"])
        if canonical is not None:
            prepared["hotel_category"] = canonical
    if "room_type" in prepared:
        canonical = _room_type(prepared["room_type"])
        if canonical is not None:
            prepared["room_type"] = canonical
    for _start, _end, flag in CITY_DATES:
        if _is_decline(prepared.get(_start)) or _is_decline(prepared.get(_end)):
            prepared[flag] = True
            prepared.pop(_start, None)
            prepared.pop(_end, None)
        elif flag in prepared:
            prepared[flag] = _as_bool(prepared[flag])
    return prepared


def _apply_declines(
    current_fields: dict[str, Any],
    outcome: ValidationOutcome,
) -> None:
    """A declined city drops its dates. Valid dates cancel a decline."""
    for start, end, flag in CITY_DATES:
        if outcome.accepted.get(flag) is not True:
            continue
        if start in outcome.accepted and end in outcome.accepted:
            outcome.accepted[flag] = False
            continue
        for name in (start, end):
            outcome.accepted.pop(name, None)
            if name in current_fields and name not in outcome.removed:
                outcome.removed.append(name)


def _reject_inverted_city_dates(
    current_fields: dict[str, Any],
    outcome: ValidationOutcome,
) -> None:
    merged = {**current_fields, **outcome.accepted}
    for start, end, _flag in CITY_DATES:
        if start not in outcome.accepted and end not in outcome.accepted:
            continue
        opening = merged.get(start)
        closing = merged.get(end)
        if not isinstance(opening, str) or not isinstance(closing, str):
            continue
        if opening < closing:
            continue
        reason = f"{start} must be before {end}"
        for name in (start, end):
            if name not in outcome.accepted:
                continue
            del outcome.accepted[name]
            outcome.clarifications.append(ClarificationRequest(name, reason))


def _mark_stay(current_fields: dict[str, Any], outcome: ValidationOutcome) -> None:
    """``stay_selected`` is true only when at least one city has both dates."""
    merged = {**current_fields, **outcome.accepted}
    for name in outcome.removed:
        merged.pop(name, None)
    if _city_complete(merged):
        outcome.accepted["stay_selected"] = True
        return
    outcome.accepted.pop("stay_selected", None)


def _city_complete(fields: dict[str, Any]) -> bool:
    for start, end, flag in CITY_DATES:
        if fields.get(flag) is True:
            continue
        opening = fields.get(start)
        closing = fields.get(end)
        if isinstance(opening, str) and isinstance(closing, str) and opening < closing:
            return True
    return False


def _room_type(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    compact = value.strip().casefold()
    return _ROOM_ALIASES.get(compact)


def _is_decline(value: Any) -> bool:
    if value is True:
        return True
    if not isinstance(value, str):
        return False
    return " ".join(value.strip().casefold().split()) in _DECLINE


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().casefold() in {"true", "yes"}:
        return True
    return False

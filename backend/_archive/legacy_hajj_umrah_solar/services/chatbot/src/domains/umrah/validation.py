"""Umrah checks on top of the shared validation engine."""

from __future__ import annotations

from datetime import date
from typing import Any

from backend.services.chatbot.src.core.validation.engine import ValidationEngine
from backend.services.chatbot.src.core.validation.models import (
    ClarificationRequest,
    FieldRules,
    ValidationOutcome,
)
from backend.services.chatbot.src.domain.enums import LeadDomain, UmrahSubType
from backend.services.chatbot.src.domain.models import ChatbotQualification
from backend.services.chatbot.src.domains.umrah.schemas import (
    CATALOG_ALLOWED_FIELDS,
    CUSTOM_ALLOWED_FIELDS,
    HOTEL_CATEGORIES,
    ROOM_TYPES,
    SHARING_TYPES,
    TRANSPORT_TYPES,
    ZIYARAT_TYPES,
)

_NIGHT_FIELDS = ("makkah_nights", "madinah_nights")
_HOTEL_FIELDS = (
    "makkah_hotel_category",
    "madinah_hotel_category",
    "hotel_category",
)
_PASSENGER_FIELDS = ("adults", "children", "infants")
_HOTEL_ALIASES = {
    "5 star": "5_star",
    "4 star": "4_star",
    "3 star": "3_star",
    "2 star": "2_star",
    "economy": "economy",
    "5star": "5_star",
    "4star": "4_star",
    "3star": "3_star",
    "2star": "2_star",
}


def custom_field_rules() -> FieldRules:
    """Enums and allowed keys for a custom Umrah inquiry."""
    return FieldRules(
        enum_fields={
            "makkah_hotel_category": HOTEL_CATEGORIES,
            "madinah_hotel_category": HOTEL_CATEGORIES,
            "room_type": ROOM_TYPES,
            "transport_type": TRANSPORT_TYPES,
        },
        allowed_fields=CUSTOM_ALLOWED_FIELDS,
    )


def catalog_field_rules() -> FieldRules:
    """Enums and allowed keys for a catalog Umrah inquiry."""
    return FieldRules(
        enum_fields={"hotel_category": HOTEL_CATEGORIES},
        allowed_fields=CATALOG_ALLOWED_FIELDS,
    )


class UmrahValidator:
    """Nights, enums, passenger defaults, and the single-star hotel copy."""

    def __init__(self) -> None:
        self._custom = ValidationEngine(custom_field_rules())
        self._catalog = ValidationEngine(catalog_field_rules())

    def applies(self, qualification: ChatbotQualification) -> bool:
        """True once the inquiry is catalog or custom Umrah."""
        return (
            qualification.lead_type == LeadDomain.UMRAH.value
            and qualification.sub_type
            in {UmrahSubType.CUSTOM.value, UmrahSubType.CATALOG.value}
        )

    def validate(
        self,
        *,
        current_fields: dict[str, Any],
        updates: dict[str, Any],
        sub_type: str | None,
    ) -> ValidationOutcome:
        """Run the shared engine, then the Umrah rules."""
        prepared = _normalize(updates)
        engine = (
            self._catalog if sub_type == UmrahSubType.CATALOG.value else self._custom
        )
        outcome = engine.validate(current_fields=current_fields, updates=prepared)
        _canonicalize(outcome, "sharing_type", SHARING_TYPES)
        _canonicalize(outcome, "ziyarat_type", ZIYARAT_TYPES)
        _require_bool(outcome, "ziyarat_required")
        _reject_nights(current_fields, outcome)
        if sub_type == UmrahSubType.CUSTOM.value:
            _mirror_hotel_category(current_fields, outcome)
        _default_passengers(current_fields, updates, outcome)
        return outcome


def _normalize(updates: dict[str, Any]) -> dict[str, Any]:
    prepared = dict(updates)
    for name in _NIGHT_FIELDS:
        if name not in prepared:
            continue
        parsed = _whole_number(prepared[name])
        if parsed is not None:
            prepared[name] = parsed
    for name in _HOTEL_FIELDS:
        if name not in prepared:
            continue
        canonical = _hotel_category(prepared[name])
        if canonical is not None:
            prepared[name] = canonical
    return prepared


def _canonicalize(
    outcome: ValidationOutcome,
    field_name: str,
    allowed: frozenset[str],
) -> None:
    if field_name not in outcome.accepted:
        return
    canonical = _match_enum(outcome.accepted[field_name], allowed)
    if canonical is None:
        del outcome.accepted[field_name]
        outcome.clarifications.append(
            ClarificationRequest(field_name, f"{field_name} is not an allowed value")
        )
        return
    outcome.accepted[field_name] = canonical


def _require_bool(outcome: ValidationOutcome, field_name: str) -> None:
    if field_name not in outcome.accepted:
        return
    if isinstance(outcome.accepted[field_name], bool):
        return
    del outcome.accepted[field_name]
    outcome.clarifications.append(
        ClarificationRequest(field_name, f"{field_name} must be true or false")
    )


def _reject_nights(current_fields: dict[str, Any], outcome: ValidationOutcome) -> None:
    for name in _NIGHT_FIELDS:
        if name not in outcome.accepted:
            continue
        value = outcome.accepted[name]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            del outcome.accepted[name]
            outcome.clarifications.append(
                ClarificationRequest(name, f"{name} must be at least 1")
            )
    merged = {**current_fields, **outcome.accepted}
    confirmed: list[int] = []
    for name in _NIGHT_FIELDS:
        night = _as_night(merged.get(name))
        if night is None:
            return
        confirmed.append(night)
    departure = merged.get("departure_date")
    returning = merged.get("return_date")
    if not isinstance(departure, str) or not isinstance(returning, str):
        return
    try:
        span = (date.fromisoformat(returning) - date.fromisoformat(departure)).days
    except ValueError:
        return
    if span <= 0 or sum(confirmed) <= span:
        return
    reason = "makkah_nights and madinah_nights must fit the travel dates"
    for name in _NIGHT_FIELDS:
        if name not in outcome.accepted:
            continue
        del outcome.accepted[name]
        outcome.clarifications.append(ClarificationRequest(name, reason))


def _mirror_hotel_category(
    current_fields: dict[str, Any],
    outcome: ValidationOutcome,
) -> None:
    """One stated star category fills the city that was left blank."""
    rejected = {item.field for item in outcome.clarifications}
    merged = {**current_fields, **outcome.accepted}
    makkah = merged.get("makkah_hotel_category")
    madinah = merged.get("madinah_hotel_category")
    if makkah and not madinah and "madinah_hotel_category" not in rejected:
        outcome.accepted["madinah_hotel_category"] = makkah
    elif madinah and not makkah and "makkah_hotel_category" not in rejected:
        outcome.accepted["makkah_hotel_category"] = madinah


def _default_passengers(
    current_fields: dict[str, Any],
    updates: dict[str, Any],
    outcome: ValidationOutcome,
) -> None:
    """Omitted children and infants become 0 when the passenger group is answered."""
    mentioned = set(_PASSENGER_FIELDS) & set(updates)
    if not mentioned and "adults" not in outcome.accepted:
        return
    merged = {**current_fields, **outcome.accepted}
    if "adults" not in merged:
        return
    rejected = {item.field for item in outcome.clarifications}
    for name in ("children", "infants"):
        if name in merged or name in rejected:
            continue
        outcome.accepted[name] = 0


def _whole_number(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _as_night(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _hotel_category(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    compact = " ".join(
        value.strip().casefold().replace("_", " ").replace("-", " ").split()
    )
    if compact in _HOTEL_ALIASES:
        return _HOTEL_ALIASES[compact]
    return _HOTEL_ALIASES.get(compact.replace(" ", ""))


def _match_enum(value: Any, allowed: frozenset[str]) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    for item in allowed:
        if item.casefold() == text.casefold():
            return item
    return None

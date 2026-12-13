"""Deterministic checks for extracted qualification values."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from backend.services.chatbot.src.core.validation.models import (
    ClarificationRequest,
    FieldRules,
    ValidationOutcome,
)

DATE_FIELDS = frozenset(
    {
        "departure_date",
        "return_date",
        "check_in",
        "check_out",
        "travel_date",
        "makkah_check_in",
        "makkah_check_out",
        "madinah_check_in",
        "madinah_check_out",
    }
)
COUNT_FIELDS = frozenset(
    {
        "adults",
        "children",
        "infants",
        "traveller_count",
        "rooms",
    }
)
ENUM_FIELDS = frozenset(
    {
        "hotel_category",
        "makkah_hotel_category",
        "madinah_hotel_category",
        "room_type",
        "transport_type",
        "cabin_class",
    }
)
CITY_FIELDS = frozenset({"departure_city", "origin", "destination", "city"})
MIN_ONE_FIELDS = frozenset({"adults"})


class ValidationEngine:
    """Accept, reject, or clarify extracted values. The model does not vote again."""

    def __init__(self, rules: FieldRules | None = None) -> None:
        self._rules = rules or FieldRules()

    def validate(
        self,
        *,
        current_fields: dict[str, Any],
        updates: dict[str, Any],
    ) -> ValidationOutcome:
        """Check proposed values against the current qualification."""
        outcome = ValidationOutcome()
        for name, value in updates.items():
            if not isinstance(name, str) or not name.strip():
                continue
            field_name = name.strip()
            if (
                self._rules.allowed_fields is not None
                and field_name not in self._rules.allowed_fields
            ):
                continue
            parsed, reason = self._parse_field(field_name, value)
            if reason is not None or parsed is None:
                outcome.clarifications.append(
                    ClarificationRequest(
                        field_name,
                        reason or f"{field_name} is not a usable value",
                    )
                )
                continue
            outcome.accepted[field_name] = parsed
        self._reject_inverted_dates(current_fields, outcome)
        return outcome

    def _parse_field(self, field_name: str, value: Any) -> tuple[Any, str | None]:
        if value is None:
            return None, f"{field_name} is empty"
        if field_name in DATE_FIELDS:
            parsed = _parse_date(value)
            if parsed is None:
                return None, f"{field_name} must be an ISO date"
            return parsed, None
        if field_name in COUNT_FIELDS:
            parsed = _parse_count(value)
            if parsed is None:
                return None, f"{field_name} must be a whole number"
            if parsed < 0:
                return None, f"{field_name} cannot be negative"
            if field_name in MIN_ONE_FIELDS and parsed < 1:
                return None, f"{field_name} must be at least 1"
            return parsed, None
        if field_name in ENUM_FIELDS:
            canonical = _canonical_enum(field_name, value, self._rules)
            if canonical is None:
                return None, f"{field_name} is not an allowed value"
            return canonical, None
        if field_name in CITY_FIELDS:
            canonical = _canonical_city(value, self._rules)
            if canonical is None:
                return None, f"{field_name} is not a known city"
            return canonical, None
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None, f"{field_name} is empty"
            return text, None
        if isinstance(value, (int, float, bool)):
            return value, None
        return None, f"{field_name} is not a usable value"

    @staticmethod
    def _reject_inverted_dates(
        current_fields: dict[str, Any],
        outcome: ValidationOutcome,
    ) -> None:
        merged = dict(current_fields)
        merged.update(outcome.accepted)
        departure = merged.get("departure_date")
        returning = merged.get("return_date")
        if not isinstance(departure, str) or not isinstance(returning, str):
            return
        if departure < returning:
            return
        reason = "departure_date must be before return_date"
        for field_name in ("departure_date", "return_date"):
            if field_name not in outcome.accepted:
                continue
            del outcome.accepted[field_name]
            outcome.clarifications.append(ClarificationRequest(field_name, reason))


_MONTHS = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}


def _parse_date(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    iso_text = text.split("T", 1)[0]
    try:
        return date.fromisoformat(iso_text).isoformat()
    except ValueError:
        pass
    for fmt in ("%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return _parse_english_date(text)


def _parse_english_date(text: str) -> str | None:
    parts = text.replace(",", " ").split()
    if len(parts) != 3:
        return None
    month = _MONTHS.get(parts[1].casefold())
    day_text = parts[0]
    year_text = parts[2]
    if month is None:
        month = _MONTHS.get(parts[0].casefold())
        day_text = parts[1]
    if month is None or not day_text.isdigit() or not year_text.isdigit():
        return None
    try:
        return date(int(year_text), month, int(day_text)).isoformat()
    except ValueError:
        return None


def _parse_count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not value.is_integer():
            return None
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        sign = 1
        if text.startswith("-"):
            sign = -1
            text = text[1:]
        if text.isdigit():
            return sign * int(text)
    return None


def _canonical_enum(field_name: str, value: Any, rules: FieldRules) -> str | None:
    allowed = rules.enum_fields.get(field_name)
    if not allowed or isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    for item in allowed:
        if item.casefold() == text.casefold():
            return item
    return None


def _canonical_city(value: Any, rules: FieldRules) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if not rules.cities:
        return text
    return rules.cities.get(text.casefold())

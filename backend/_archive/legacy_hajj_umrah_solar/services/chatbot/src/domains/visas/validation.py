"""Umrah visa checks on top of the shared validation engine."""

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
from backend.services.chatbot.src.domains.umrah.validation import _default_passengers
from backend.services.chatbot.src.domains.visas.schemas import (
    VISA_ALLOWED_FIELDS,
    VISA_DAY_COUNTS,
    VISA_TRANSPORT_OPTIONS,
)

_TRANSPORT_ALIASES = {
    "with transport": "with_transport",
    "with_transport": "with_transport",
    "with": "with_transport",
    "without transport": "without_transport",
    "without_transport": "without_transport",
    "without": "without_transport",
}


def visa_field_rules() -> FieldRules:
    """Enums and allowed keys for an Umrah visa inquiry."""
    return FieldRules(
        enum_fields={"visa_transport_option": VISA_TRANSPORT_OPTIONS},
        allowed_fields=VISA_ALLOWED_FIELDS,
    )


class VisaValidator:
    """Transport option, 30/60/90 day length, and passenger defaults."""

    def __init__(self) -> None:
        self._engine = ValidationEngine(visa_field_rules())

    def applies(self, qualification: ChatbotQualification) -> bool:
        """True once the inquiry is a visa."""
        return qualification.lead_type == LeadDomain.VISA.value

    def validate(
        self,
        *,
        current_fields: dict[str, Any],
        updates: dict[str, Any],
        sub_type: str | None,
    ) -> ValidationOutcome:
        """Run the shared engine, then keep only 30, 60, or 90 days."""
        del sub_type
        prepared = _normalize(updates)
        outcome = self._engine.validate(current_fields=current_fields, updates=prepared)
        _require_visa_days(outcome)
        _default_passengers(current_fields, updates, outcome)
        return outcome


def _normalize(updates: dict[str, Any]) -> dict[str, Any]:
    prepared = dict(updates)
    if "visa_transport_option" in prepared:
        canonical = _transport(prepared["visa_transport_option"])
        if canonical is not None:
            prepared["visa_transport_option"] = canonical
    if "visa_days" in prepared:
        parsed = _days(prepared["visa_days"])
        if parsed is not None:
            prepared["visa_days"] = parsed
    return prepared


def _require_visa_days(outcome: ValidationOutcome) -> None:
    if "visa_days" not in outcome.accepted:
        return
    value = outcome.accepted["visa_days"]
    if (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value in VISA_DAY_COUNTS
    ):
        return
    del outcome.accepted["visa_days"]
    outcome.clarifications.append(
        ClarificationRequest("visa_days", "visa_days must be 30, 60, or 90")
    )


def _transport(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    compact = " ".join(value.strip().casefold().replace("_", " ").split())
    if compact in _TRANSPORT_ALIASES:
        return _TRANSPORT_ALIASES[compact]
    return _TRANSPORT_ALIASES.get(compact.replace(" ", "_"))


def _days(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        digits = "".join(character for character in value if character.isdigit())
        if digits:
            return int(digits)
    return None

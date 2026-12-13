"""Flight checks on top of the shared validation engine."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.validation.engine import ValidationEngine
from backend.services.chatbot.src.core.validation.models import (
    FieldRules,
    ValidationOutcome,
)
from backend.services.chatbot.src.domain.enums import LeadDomain
from backend.services.chatbot.src.domain.models import ChatbotQualification
from backend.services.chatbot.src.domains.flights.schemas import (
    FLIGHT_ALLOWED_FIELDS,
    FLIGHT_TYPES,
)
from backend.services.chatbot.src.domains.umrah.validation import _default_passengers

_FLIGHT_TYPE_ALIASES = {
    "one way": "one_way",
    "one-way": "one_way",
    "oneway": "one_way",
    "return": "return",
    "round trip": "return",
    "roundtrip": "return",
    "two way": "return",
    "return ticket": "return",
}


def flight_field_rules() -> FieldRules:
    """Enums and allowed keys for a flight inquiry."""
    return FieldRules(
        enum_fields={"flight_type": FLIGHT_TYPES},
        allowed_fields=FLIGHT_ALLOWED_FIELDS,
    )


class FlightValidator:
    """Flight type, one-way dates, and passenger defaults."""

    def __init__(self) -> None:
        self._engine = ValidationEngine(flight_field_rules())

    def applies(self, qualification: ChatbotQualification) -> bool:
        """True once the inquiry is a flight."""
        return qualification.lead_type == LeadDomain.FLIGHT.value

    def validate(
        self,
        *,
        current_fields: dict[str, Any],
        updates: dict[str, Any],
        sub_type: str | None,
    ) -> ValidationOutcome:
        """Run the shared engine, then drop a return date on a one-way ticket."""
        del sub_type
        prepared = _normalize(updates)
        outcome = self._engine.validate(current_fields=current_fields, updates=prepared)
        _drop_one_way_return(current_fields, outcome)
        _default_passengers(current_fields, updates, outcome)
        return outcome


def _normalize(updates: dict[str, Any]) -> dict[str, Any]:
    prepared = dict(updates)
    if "flight_type" not in prepared:
        return prepared
    canonical = _flight_type(prepared["flight_type"])
    if canonical is not None:
        prepared["flight_type"] = canonical
    return prepared


def _flight_type(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    compact = " ".join(
        value.strip().casefold().replace("_", " ").replace("-", " ").split()
    )
    if compact in _FLIGHT_TYPE_ALIASES:
        return _FLIGHT_TYPE_ALIASES[compact]
    return _FLIGHT_TYPE_ALIASES.get(compact.replace(" ", ""))


def _drop_one_way_return(
    current_fields: dict[str, Any],
    outcome: ValidationOutcome,
) -> None:
    """A one-way ticket does not keep a return date."""
    merged = {**current_fields, **outcome.accepted}
    if merged.get("flight_type") != "one_way":
        return
    outcome.accepted.pop("return_date", None)
    if "return_date" in current_fields:
        outcome.removed.append("return_date")
    outcome.clarifications = [
        item for item in outcome.clarifications if item.field != "return_date"
    ]

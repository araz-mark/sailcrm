"""Hint and example phrasing for each Umrah visa question group."""

from __future__ import annotations

from backend.services.chatbot.src.domains.umrah.questions.custom import (
    example_from_wording,
)
from backend.services.chatbot.src.domains.visas.schemas import VISA_GROUPS

PASSENGER_EXAMPLE = "How many adults, children, and infants will travel?"
TRANSPORT_EXAMPLE = "Do you want the visa with transport or without transport?"
DAYS_EXAMPLE = "Do you need a 30, 60, or 90 day visa?"

VISA_WORDING: dict[tuple[str, ...], tuple[str, str]] = {
    ("adults", "children", "infants"): ("passengers", PASSENGER_EXAMPLE),
    ("visa_transport_option",): ("visa transport", TRANSPORT_EXAMPLE),
    ("visa_days",): ("visa days", DAYS_EXAMPLE),
}


def example_for(field_names: tuple[str, ...]) -> str | None:
    """Return the example for these visa fields."""
    return example_from_wording(
        VISA_WORDING,
        tuple(group.fields for group in VISA_GROUPS),
        field_names,
    )

"""Hint and example phrasing for each catalog Umrah question group."""

from __future__ import annotations

from backend.services.chatbot.src.domains.umrah.questions.custom import (
    example_from_wording,
)
from backend.services.chatbot.src.domains.umrah.schemas import CATALOG_GROUPS

PASSENGER_EXAMPLE = "How many adults, children, and infants will travel?"
DEPARTURE_CITY_EXAMPLE = "Which city will you depart from?"
TRAVEL_DATES_EXAMPLE = "What are your departure and return dates?"
HOTEL_EXAMPLE = "Which hotel star category should the package list use?"

CATALOG_WORDING: dict[tuple[str, ...], tuple[str, str]] = {
    ("adults", "children", "infants"): ("passengers", PASSENGER_EXAMPLE),
    ("departure_city",): ("departure city", DEPARTURE_CITY_EXAMPLE),
    ("departure_date", "return_date"): ("travel dates", TRAVEL_DATES_EXAMPLE),
    ("hotel_category",): ("hotel category", HOTEL_EXAMPLE),
}


def example_for(field_names: tuple[str, ...]) -> str | None:
    """Return the example for these catalog fields."""
    return example_from_wording(
        CATALOG_WORDING,
        tuple(group.fields for group in CATALOG_GROUPS),
        field_names,
    )

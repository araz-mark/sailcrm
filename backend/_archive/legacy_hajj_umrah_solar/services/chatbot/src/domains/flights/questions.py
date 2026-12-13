"""Hint and example phrasing for each flight question group."""

from __future__ import annotations

from backend.services.chatbot.src.domains.flights.schemas import FLIGHT_GROUPS
from backend.services.chatbot.src.domains.umrah.questions.custom import (
    example_from_wording,
)

FLIGHT_TYPE_EXAMPLE = "Do you want a one-way ticket or a return ticket?"
DESTINATION_EXAMPLE = "Which city are you flying to?"
DEPARTURE_CITY_EXAMPLE = "Which city will you depart from?"
DEPARTURE_DATE_EXAMPLE = "What is your departure date?"
TRAVEL_DATES_EXAMPLE = "What are your departure and return dates?"
PASSENGER_EXAMPLE = "How many adults, children, and infants will travel?"

FLIGHT_WORDING: dict[tuple[str, ...], tuple[str, str]] = {
    ("flight_type",): ("one way or return", FLIGHT_TYPE_EXAMPLE),
    ("destination",): ("destination", DESTINATION_EXAMPLE),
    ("departure_city",): ("departure city", DEPARTURE_CITY_EXAMPLE),
    ("departure_date",): ("travel dates", DEPARTURE_DATE_EXAMPLE),
    ("departure_date", "return_date"): ("travel dates", TRAVEL_DATES_EXAMPLE),
    ("adults", "children", "infants"): ("passengers", PASSENGER_EXAMPLE),
}


def example_for(field_names: tuple[str, ...]) -> str | None:
    """Return the example for these flight fields."""
    return example_from_wording(
        FLIGHT_WORDING,
        tuple(group.fields for group in FLIGHT_GROUPS),
        field_names,
    )

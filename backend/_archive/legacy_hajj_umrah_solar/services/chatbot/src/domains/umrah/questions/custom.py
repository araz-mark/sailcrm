"""Hint and example phrasing for each custom Umrah question group."""

from __future__ import annotations

from backend.services.chatbot.src.domains.umrah.schemas import CUSTOM_GROUPS

PASSENGER_EXAMPLE = "How many adults, children, and infants will travel?"
DEPARTURE_CITY_EXAMPLE = "Which city will you depart from?"
TRAVEL_DATES_EXAMPLE = "What are your departure and return dates?"
NIGHTS_EXAMPLE = "How many nights will you stay in Makkah and in Madinah?"
HOTEL_EXAMPLE = "Which hotel star category do you want in Makkah and Madinah?"
ROOM_EXAMPLE = "Which room type do you want: double, triple, quad, or quint?"
SHARING_EXAMPLE = "Should the room be private or sharing?"
TRANSPORT_EXAMPLE = "Do you want private transport, sharing transport, or none?"
ZIYARAT_EXAMPLE = "Do you want ziyarat?"
ZIYARAT_TYPE_EXAMPLE = "Should ziyarat be private or sharing?"

# Hint text matches the question group. The example is wording for the reply stub.
CUSTOM_WORDING: dict[tuple[str, ...], tuple[str, str]] = {
    ("adults", "children", "infants"): ("passengers", PASSENGER_EXAMPLE),
    ("departure_city",): ("departure city", DEPARTURE_CITY_EXAMPLE),
    ("departure_date", "return_date"): ("travel dates", TRAVEL_DATES_EXAMPLE),
    ("makkah_nights", "madinah_nights"): ("nights", NIGHTS_EXAMPLE),
    ("makkah_hotel_category", "madinah_hotel_category"): (
        "hotel category",
        HOTEL_EXAMPLE,
    ),
    ("room_type",): ("room type", ROOM_EXAMPLE),
    ("sharing_type",): ("sharing type", SHARING_EXAMPLE),
    ("transport_type",): ("transport", TRANSPORT_EXAMPLE),
    ("ziyarat_required", "ziyarat_type"): ("ziyarat", ZIYARAT_EXAMPLE),
    ("ziyarat_type",): ("ziyarat", ZIYARAT_TYPE_EXAMPLE),
}


def example_for(field_names: tuple[str, ...]) -> str | None:
    """Return the example for these fields, preferring an exact group match."""
    return example_from_wording(
        CUSTOM_WORDING,
        tuple(group.fields for group in CUSTOM_GROUPS),
        field_names,
    )


def example_from_wording(
    wording: dict[tuple[str, ...], tuple[str, str]],
    group_fields: tuple[tuple[str, ...], ...],
    field_names: tuple[str, ...],
) -> str | None:
    """Return the example whose fields match, or the smallest group that contains them."""
    asked = tuple(field_names)
    if not asked:
        return None
    if asked in wording:
        return wording[asked][1]
    containing = [fields for fields in group_fields if set(asked) <= set(fields)]
    if not containing:
        return None
    containing.sort(key=len)
    match = wording.get(containing[0])
    if match is None:
        return None
    return match[1]

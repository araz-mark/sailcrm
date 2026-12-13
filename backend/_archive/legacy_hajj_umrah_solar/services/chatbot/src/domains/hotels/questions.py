"""Hint and example phrasing for each hotel question group."""

from __future__ import annotations

from backend.services.chatbot.src.domains.hotels.schemas import HOTEL_GROUPS
from backend.services.chatbot.src.domains.umrah.questions.custom import (
    example_from_wording,
)

MAKKAH_DATES_EXAMPLE = "Which dates will you stay in Makkah, from and to?"
MADINAH_DATES_EXAMPLE = "Which dates will you stay in Madinah, from and to?"
CITY_EXAMPLE = "Which city will you stay in, Makkah or Madinah?"
HOTEL_EXAMPLE = "Which hotel star do you want: 5, 4, 3, 2, or economy?"
ROOM_EXAMPLE = "Which room type do you want: quint, quad, triple, or double?"
SHARING_EXAMPLE = "Should the room be private or sharing?"

HOTEL_WORDING: dict[tuple[str, ...], tuple[str, str]] = {
    ("makkah_check_in", "makkah_check_out"): ("Makkah dates", MAKKAH_DATES_EXAMPLE),
    ("madinah_check_in", "madinah_check_out"): ("Madinah dates", MADINAH_DATES_EXAMPLE),
    ("stay_selected",): ("city", CITY_EXAMPLE),
    ("hotel_category",): ("hotel category", HOTEL_EXAMPLE),
    ("room_type",): ("room type", ROOM_EXAMPLE),
    ("sharing_type",): ("sharing type", SHARING_EXAMPLE),
}


def example_for(field_names: tuple[str, ...]) -> str | None:
    """Return the example for these hotel fields."""
    return example_from_wording(
        HOTEL_WORDING,
        tuple(group.fields for group in HOTEL_GROUPS),
        field_names,
    )

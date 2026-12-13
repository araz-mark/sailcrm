"""Map a completed hotel qualification onto a hotels-only calculation body."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any


def map_hotel_qualification(qualification: dict[str, Any]) -> dict[str, Any]:
    """Build the calculator body from the cities the customer is staying in.

    Nights are the days between each city's check-in and check-out. The
    calculator lays those nights in check-in order from the first check-in.
    Passenger counts are not on the qualification row. The request sends one
    adult so the hotel calculator can run; the rate itself is per night.
    """
    stays = _stays(qualification)
    if not stays:
        raise ValueError("at least one hotel city is required")
    stays.sort(key=lambda item: item[1])
    first_check_in = stays[0][1]
    nights = sum(item[2] for item in stays)
    return_on = first_check_in + timedelta(days=nights)
    category = str(qualification["hotel_category"])
    legs = [
        {"city": city, "nights": night_count} for city, _start, night_count in stays
    ]
    makkah_nights = sum(
        night_count for city, _start, night_count in stays if city == "makkah"
    )
    madinah_nights = sum(
        night_count for city, _start, night_count in stays if city == "madinah"
    )
    return {
        "flights_required": False,
        "hotels_required": True,
        "visas_required": False,
        "transport_required": False,
        "include_ziyarat": False,
        "departure_city": stays[0][0],
        "first_city": stays[0][0],
        "departure_date": first_check_in.isoformat(),
        "return_date": return_on.isoformat(),
        "adults": 1,
        "children": 0,
        "infants": 0,
        "makkah_days": makkah_nights,
        "madinah_days": madinah_nights,
        "stay_legs": legs,
        "makkah_package_category": category,
        "madinah_package_category": category,
        "room_type": qualification["room_type"],
        "sharing_type": qualification["sharing_type"],
    }


def _stays(qualification: dict[str, Any]) -> list[tuple[str, date, int]]:
    stays: list[tuple[str, date, int]] = []
    for city, start_key, end_key, flag in (
        ("makkah", "makkah_check_in", "makkah_check_out", "makkah_declined"),
        ("madinah", "madinah_check_in", "madinah_check_out", "madinah_declined"),
    ):
        if qualification.get(flag) is True:
            continue
        opening = qualification.get(start_key)
        closing = qualification.get(end_key)
        if not isinstance(opening, str) or not isinstance(closing, str):
            continue
        start = date.fromisoformat(opening)
        end = date.fromisoformat(closing)
        nights = (end - start).days
        if nights < 1:
            continue
        stays.append((city, start, nights))
    return stays

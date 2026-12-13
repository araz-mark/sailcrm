"""Map a completed flight qualification onto a flights-only calculation body."""

from __future__ import annotations

from typing import Any


def map_flight_qualification(qualification: dict[str, Any]) -> dict[str, Any]:
    """Build the calculator body. Qualification keys are not renamed in storage.

    A one-way ticket has no return date. The calculator still requires a return
    date, so that request uses the departure date. The qualification row does
    not gain a return date from this mapping.
    """
    flight_type = str(qualification["flight_type"])
    departure = str(qualification["departure_date"])
    returning = departure
    if flight_type == "return":
        returning = str(qualification["return_date"])
    return {
        "flights_required": True,
        "hotels_required": False,
        "visas_required": False,
        "transport_required": False,
        "include_ziyarat": False,
        "flight_type": flight_type,
        "departure_city": qualification["departure_city"],
        "arrival_city": qualification["destination"],
        "departure_date": departure,
        "return_date": returning,
        "adults": int(qualification["adults"]),
        "children": int(qualification.get("children") or 0),
        "infants": int(qualification.get("infants") or 0),
        "makkah_days": 0,
        "madinah_days": 0,
    }

"""Map a completed Umrah visa qualification onto a visas-only calculation body."""

from __future__ import annotations

from datetime import date
from typing import Any


def map_visa_qualification(qualification: dict[str, Any]) -> dict[str, Any]:
    """Build the calculator body. The customer is not asked for a travel date.

    Visa rate rules are valid on a date. The request uses today as that lookup
    date. It is not stored on the qualification row. ``visa_days`` selects the
    30, 60, or 90 day Umrah product.
    """
    lookup = date.today().isoformat()
    return {
        "flights_required": False,
        "hotels_required": False,
        "visas_required": True,
        "transport_required": False,
        "include_ziyarat": False,
        "visa_type": "umrah",
        "visa_days": int(qualification["visa_days"]),
        "visa_transport_option": qualification["visa_transport_option"],
        "departure_city": "n/a",
        "departure_date": lookup,
        "return_date": lookup,
        "adults": int(qualification["adults"]),
        "children": int(qualification.get("children") or 0),
        "infants": int(qualification.get("infants") or 0),
        "makkah_days": 0,
        "madinah_days": 0,
    }

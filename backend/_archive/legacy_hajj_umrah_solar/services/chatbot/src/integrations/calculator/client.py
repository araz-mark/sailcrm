"""Map a custom qualification onto the workspace calculation request and quote it."""

from __future__ import annotations

from datetime import date
from typing import Any

from backend.libs.common.config import get_config
from backend.services.chatbot.src.integrations.http import (
    ServiceResponse,
    Transport,
    request_json,
)

CALCULATOR_SCOPE = "workspace:calculate"
QUOTE_PATH = "/api/v1/internal/chatbot-calculation"

# Passenger count (adults + children + infants) selects the ziyarat vehicle.
# The customer is not asked for a vehicle name.
_VEHICLE_BANDS: tuple[tuple[int, str], ...] = (
    (3, "sedan"),
    (6, "gmc"),
    (7, "staria_h1"),
    (13, "hiace"),
    (22, "coaster"),
)


def ziyarat_vehicle(adults: int, children: int, infants: int) -> str:
    """Choose a calculator vehicle from how many people are travelling."""
    passengers = max(adults, 0) + max(children, 0) + max(infants, 0)
    for limit, vehicle in _VEHICLE_BANDS:
        if passengers <= limit:
            return vehicle
    return "bus"


def map_custom_qualification(qualification: dict[str, Any]) -> dict[str, Any]:
    """Build the section 27 calculation body. Qualification keys stay unchanged."""
    departure = date.fromisoformat(str(qualification["departure_date"]))
    returning = date.fromisoformat(str(qualification["return_date"]))
    makkah_nights = int(qualification["makkah_nights"])
    madinah_nights = int(qualification["madinah_nights"])
    adults = int(qualification["adults"])
    children = int(qualification.get("children") or 0)
    infants = int(qualification.get("infants") or 0)
    transport = str(qualification.get("transport_type") or "none")
    transport_required = transport != "none"
    include_ziyarat = bool(qualification.get("ziyarat_required"))
    body: dict[str, Any] = {
        "adults": adults,
        "children": children,
        "infants": infants,
        "departure_city": qualification["departure_city"],
        "departure_date": departure.isoformat(),
        "return_date": returning.isoformat(),
        "total_days": (returning - departure).days + 1,
        "makkah_days": makkah_nights,
        "madinah_days": madinah_nights,
        "stay_legs": [
            {"city": "makkah", "nights": makkah_nights},
            {"city": "madinah", "nights": madinah_nights},
        ],
        "makkah_package_category": qualification["makkah_hotel_category"],
        "madinah_package_category": qualification["madinah_hotel_category"],
        "room_type": qualification["room_type"],
        "sharing_type": qualification["sharing_type"],
        "transport_required": transport_required,
        "transport_type": transport if transport_required else "",
        "include_ziyarat": include_ziyarat,
        "ziyarat_selections": [],
    }
    if include_ziyarat:
        vehicle = ziyarat_vehicle(adults, children, infants)
        selections = []
        if makkah_nights > 0:
            selections.append({"city": "makkah", "vehicle_type": vehicle})
        if madinah_nights > 0:
            selections.append({"city": "madinah", "vehicle_type": vehicle})
        body["ziyarat_selections"] = selections
    return body


class CalculatorClient:
    """Call the workspace quote route. Arithmetic stays in the calculator."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        transport: Transport | None = None,
    ) -> None:
        self._base_url = (base_url or get_config().microservice.api_gateway_url).rstrip(
            "/"
        )
        self._transport = transport

    async def quote(
        self,
        *,
        tenant_id: str,
        pricing_context: str,
        qualification: dict[str, Any],
    ) -> ServiceResponse:
        """Post a custom Umrah calculation. The qualification dict is not modified."""
        return await self.quote_calculation(
            tenant_id=tenant_id,
            pricing_context=pricing_context,
            calculation=map_custom_qualification(qualification),
        )

    async def quote_calculation(
        self,
        *,
        tenant_id: str,
        pricing_context: str,
        calculation: dict[str, Any],
    ) -> ServiceResponse:
        """Post a calculation body. Arithmetic stays in the package calculator."""
        body = {
            "tenant_id": tenant_id,
            "pricing_context": pricing_context,
            "calculation": calculation,
        }
        return await request_json(
            "POST",
            f"{self._base_url}{QUOTE_PATH}",
            body=body,
            target="workspace",
            scopes=[CALCULATOR_SCOPE],
            transport=self._transport,
        )

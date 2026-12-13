"""Question examples for every registered lead type."""

from __future__ import annotations

from backend.services.chatbot.src.domain.enums import LeadDomain
from backend.services.chatbot.src.domains.flights.questions import (
    example_for as flight_example_for,
)
from backend.services.chatbot.src.domains.hotels.questions import (
    example_for as hotel_example_for,
)
from backend.services.chatbot.src.domains.umrah.questions import (
    example_for as umrah_example_for,
)
from backend.services.chatbot.src.domains.visas.questions import (
    example_for as visa_example_for,
)


def example_for(
    lead_type: str | None,
    sub_type: str | None,
    field_names: tuple[str, ...],
) -> str | None:
    """Return the example sentence for the group that covers these fields."""
    if lead_type == LeadDomain.FLIGHT.value:
        return flight_example_for(field_names)
    if lead_type == LeadDomain.VISA.value:
        return visa_example_for(field_names)
    if lead_type == LeadDomain.HOTEL.value:
        return hotel_example_for(field_names)
    return umrah_example_for(sub_type, field_names)

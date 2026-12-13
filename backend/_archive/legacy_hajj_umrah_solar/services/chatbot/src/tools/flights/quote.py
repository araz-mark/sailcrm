"""Flight quote. The calculator owns the fare."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.domains.flights.calculation import (
    map_flight_qualification,
)
from backend.services.chatbot.src.domains.flights.schemas import QUOTE_FLIGHT
from backend.services.chatbot.src.integrations.calculator.client import CalculatorClient
from backend.services.chatbot.src.integrations.crm.client import CrmClient
from backend.services.chatbot.src.tools.qualify import quote_and_assign


async def quote_flight(
    payload: ToolCallInput,
    *,
    calculator: CalculatorClient | None = None,
    crm: CrmClient | None = None,
) -> dict[str, Any]:
    """Quote a completed flight qualification and assign the flight lead."""
    return await quote_and_assign(
        QUOTE_FLIGHT,
        payload,
        map_flight_qualification,
        calculator=calculator,
        crm=crm,
    )

"""Hotel quote. The calculator owns the rate."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.domains.hotels.calculation import (
    map_hotel_qualification,
)
from backend.services.chatbot.src.domains.hotels.schemas import QUOTE_HOTEL
from backend.services.chatbot.src.integrations.calculator.client import CalculatorClient
from backend.services.chatbot.src.integrations.crm.client import CrmClient
from backend.services.chatbot.src.tools.qualify import quote_and_assign


async def quote_hotel(
    payload: ToolCallInput,
    *,
    calculator: CalculatorClient | None = None,
    crm: CrmClient | None = None,
) -> dict[str, Any]:
    """Quote a completed hotel qualification and assign the hotel lead."""
    return await quote_and_assign(
        QUOTE_HOTEL,
        payload,
        map_hotel_qualification,
        calculator=calculator,
        crm=crm,
    )

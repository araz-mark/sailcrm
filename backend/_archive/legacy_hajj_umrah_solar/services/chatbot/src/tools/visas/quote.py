"""Umrah visa quote. The calculator owns the fee."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.domains.visas.calculation import (
    map_visa_qualification,
)
from backend.services.chatbot.src.domains.visas.schemas import QUOTE_VISA
from backend.services.chatbot.src.integrations.calculator.client import CalculatorClient
from backend.services.chatbot.src.integrations.crm.client import CrmClient
from backend.services.chatbot.src.tools.qualify import quote_and_assign


async def quote_visa(
    payload: ToolCallInput,
    *,
    calculator: CalculatorClient | None = None,
    crm: CrmClient | None = None,
) -> dict[str, Any]:
    """Quote a completed Umrah visa qualification and assign the visa lead."""
    return await quote_and_assign(
        QUOTE_VISA,
        payload,
        map_visa_qualification,
        calculator=calculator,
        crm=crm,
    )

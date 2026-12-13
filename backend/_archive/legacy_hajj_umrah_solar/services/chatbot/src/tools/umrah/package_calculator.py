"""Custom package quote. The calculator service owns the arithmetic."""

from __future__ import annotations

from typing import Any

import httpx

from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.domains.umrah.schemas import CALCULATE_CUSTOM_PACKAGE
from backend.services.chatbot.src.integrations.calculator.client import CalculatorClient

CALCULATOR_UNAVAILABLE = "calculator_unavailable"


def _failure(error_code: str) -> dict[str, Any]:
    return {
        "success": False,
        "tool": CALCULATE_CUSTOM_PACKAGE,
        "data": {"error_code": error_code},
    }


async def calculate_custom_package(
    payload: ToolCallInput,
    *,
    client: CalculatorClient | None = None,
) -> dict[str, Any]:
    """Quote a completed custom qualification. Timeout and HTTP 5xx stay structured."""
    calculator = client or CalculatorClient()
    try:
        response = await calculator.quote(
            tenant_id=payload.tenant_id,
            pricing_context=payload.pricing_context,
            qualification=dict(payload.qualification),
        )
    except httpx.TimeoutException:
        return _failure(CALCULATOR_UNAVAILABLE)
    if response.status_code >= 500:
        return _failure(CALCULATOR_UNAVAILABLE)
    if response.status_code >= 400:
        return _failure(CALCULATOR_UNAVAILABLE)
    body = response.body
    return {
        "success": True,
        "tool": CALCULATE_CUSTOM_PACKAGE,
        "data": {
            "currency": body.get("currency"),
            "total": body.get("total"),
            "hotels": body.get("hotels") or [],
            "visa": body.get("visa") or {},
            "transport": body.get("transport") or {},
            "pricing_context": payload.pricing_context,
        },
    }

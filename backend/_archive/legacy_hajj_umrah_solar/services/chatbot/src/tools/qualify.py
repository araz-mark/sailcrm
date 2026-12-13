"""Quote one component, then create and assign the lead."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx

from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.integrations.calculator.client import CalculatorClient
from backend.services.chatbot.src.integrations.crm.client import CrmClient
from backend.services.chatbot.src.tools.crm._result import send_lead
from backend.services.chatbot.src.tools.umrah.package_calculator import (
    CALCULATOR_UNAVAILABLE,
)

QualificationMapper = Callable[[dict[str, Any]], dict[str, Any]]


def quote_failure(tool_name: str, error_code: str) -> dict[str, Any]:
    """Structured failure. The qualification row is left unchanged by the caller."""
    return {
        "success": False,
        "tool": tool_name,
        "data": {"error_code": error_code},
    }


async def quote_and_assign(
    tool_name: str,
    payload: ToolCallInput,
    mapper: QualificationMapper,
    *,
    calculator: CalculatorClient | None = None,
    crm: CrmClient | None = None,
) -> dict[str, Any]:
    """Price the mapped qualification, then create and assign the lead."""
    try:
        calculation = mapper(dict(payload.qualification))
    except (KeyError, TypeError, ValueError):
        return quote_failure(tool_name, CALCULATOR_UNAVAILABLE)
    client = calculator or CalculatorClient()
    try:
        response = await client.quote_calculation(
            tenant_id=payload.tenant_id,
            pricing_context=payload.pricing_context,
            calculation=calculation,
        )
    except httpx.TimeoutException:
        return quote_failure(tool_name, CALCULATOR_UNAVAILABLE)
    if response.status_code >= 400:
        return quote_failure(tool_name, CALCULATOR_UNAVAILABLE)
    data = _quote_data(response.body, payload.pricing_context)
    crm_client = crm or CrmClient()
    lead = await send_lead(
        tool_name,
        payload,
        client=crm_client,
        lead_id=payload.lead_id,
    )
    if not lead.get("success"):
        failed = dict(lead.get("data") or {})
        failed.update(data)
        return {"success": False, "tool": tool_name, "data": failed}
    lead_id = str(lead["data"]["lead_id"])
    data["lead_id"] = lead_id
    assigned = await send_lead(
        tool_name,
        payload,
        client=crm_client,
        lead_id=UUID(lead_id),
        assign=True,
    )
    if not assigned.get("success"):
        failed = dict(assigned.get("data") or {})
        failed.update(data)
        return {"success": False, "tool": tool_name, "data": failed}
    if assigned["data"].get("assigned_user") is not None:
        data["assigned_user"] = assigned["data"]["assigned_user"]
    return {"success": True, "tool": tool_name, "data": data}


def _quote_data(body: dict[str, Any], pricing_context: str) -> dict[str, Any]:
    data: dict[str, Any] = {
        "currency": body.get("currency"),
        "total": body.get("total"),
        "pricing_context": pricing_context,
    }
    for key in ("hotels", "visa", "transport", "flights"):
        if key in body:
            data[key] = body.get(key)
    return data

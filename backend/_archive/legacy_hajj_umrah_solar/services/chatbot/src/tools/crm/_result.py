"""Shared CRM tool result shape."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx

from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.integrations.crm.client import (
    CrmClient,
    lead_request_body,
)
from backend.services.chatbot.src.integrations.http import ServiceResponse

CRM_UNAVAILABLE = "crm_unavailable"


def crm_failure(
    tool_name: str, error_code: str, lead_id: UUID | None = None
) -> dict[str, Any]:
    """Structured failure. A known lead id is kept so the next write updates it."""
    data: dict[str, Any] = {"error_code": error_code}
    if lead_id is not None:
        data["lead_id"] = str(lead_id)
    return {"success": False, "tool": tool_name, "data": data}


def crm_success(tool_name: str, lead_id: str, **extra: Any) -> dict[str, Any]:
    """Structured success carrying the leads-service id."""
    return {
        "success": True,
        "tool": tool_name,
        "data": {"lead_id": str(lead_id), **extra},
    }


async def send_lead(
    tool_name: str,
    payload: ToolCallInput,
    *,
    client: CrmClient,
    lead_id: UUID | None,
    assign: bool = False,
) -> dict[str, Any]:
    """Create, update, or assign. HTTP failures do not drop the qualification."""
    try:
        body = lead_request_body(payload)
    except ValueError:
        return crm_failure(tool_name, "unsupported_lead_type", lead_id)
    try:
        if assign and lead_id is not None:
            response = await client.assign_lead(lead_id, body)
        elif lead_id is not None:
            response = await client.update_lead(lead_id, body)
        else:
            response = await client.create_lead(body)
    except httpx.TimeoutException:
        return crm_failure(tool_name, CRM_UNAVAILABLE, lead_id)
    return _from_response(tool_name, response, lead_id)


def _from_response(
    tool_name: str,
    response: ServiceResponse,
    lead_id: UUID | None,
) -> dict[str, Any]:
    if response.status_code >= 400:
        return crm_failure(tool_name, CRM_UNAVAILABLE, lead_id)
    returned = response.body.get("id") or (
        str(lead_id) if lead_id is not None else None
    )
    if not returned:
        return crm_failure(tool_name, CRM_UNAVAILABLE, lead_id)
    extra: dict[str, Any] = {}
    if response.body.get("assigned_user") is not None:
        extra["assigned_user"] = response.body.get("assigned_user")
    return crm_success(tool_name, str(returned), **extra)

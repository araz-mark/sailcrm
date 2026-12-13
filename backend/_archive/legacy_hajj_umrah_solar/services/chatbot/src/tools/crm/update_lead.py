"""Update the lead already stored on this conversation."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.integrations.crm.client import CrmClient
from backend.services.chatbot.src.tools.crm._result import crm_failure, send_lead

TOOL_NAME = "update_lead"


async def update_lead(
    payload: ToolCallInput,
    *,
    client: CrmClient | None = None,
) -> dict[str, Any]:
    """PATCH the existing lead with the qualification snapshot and summary."""
    if payload.lead_id is None:
        return crm_failure(TOOL_NAME, "lead_missing")
    return await send_lead(
        TOOL_NAME,
        payload,
        client=client or CrmClient(),
        lead_id=payload.lead_id,
    )

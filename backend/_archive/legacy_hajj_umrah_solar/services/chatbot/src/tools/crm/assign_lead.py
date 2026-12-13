"""Ask the leads service to assign the conversation's lead."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.integrations.crm.client import CrmClient
from backend.services.chatbot.src.tools.crm._result import crm_failure, send_lead

TOOL_NAME = "assign_lead"


async def assign_lead(
    payload: ToolCallInput,
    *,
    client: CrmClient | None = None,
) -> dict[str, Any]:
    """Assignment uses the leads service routing rules."""
    if payload.lead_id is None:
        return crm_failure(TOOL_NAME, "lead_missing")
    return await send_lead(
        TOOL_NAME,
        payload,
        client=client or CrmClient(),
        lead_id=payload.lead_id,
        assign=True,
    )

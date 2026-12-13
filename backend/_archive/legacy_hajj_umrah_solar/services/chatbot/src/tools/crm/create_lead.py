"""Create a lead, or update the one already stored for this conversation."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.integrations.crm.client import CrmClient
from backend.services.chatbot.src.tools.crm._result import send_lead

TOOL_NAME = "create_lead"


async def create_lead(
    payload: ToolCallInput,
    *,
    client: CrmClient | None = None,
) -> dict[str, Any]:
    """Send the qualification snapshot. A second call updates the same lead id."""
    return await send_lead(
        TOOL_NAME,
        payload,
        client=client or CrmClient(),
        lead_id=payload.lead_id,
    )

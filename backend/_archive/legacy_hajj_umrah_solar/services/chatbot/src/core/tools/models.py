"""Input shared by every chatbot tool."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ToolCallInput(BaseModel):
    """Tenant, pricing context, and the qualification the workflow already stored."""

    model_config = ConfigDict(extra="ignore")

    tenant_id: str = Field(..., description="Tenant that owns this conversation")
    pricing_context: str = Field(..., description="client or agent pricing context")
    qualification: dict[str, Any] = Field(
        default_factory=dict,
        description="Stored qualification fields. Keys are not renamed here.",
    )
    conversation_id: UUID = Field(..., description="Engine conversation id")
    phone_number: str | None = Field(
        None, description="Customer phone on the conversation"
    )
    lead_id: UUID | None = Field(
        None,
        description="Lead already stored on this conversation, when one exists",
    )
    lead_type: str | None = Field(None, description="Chatbot lead type")
    sub_type: str | None = Field(None, description="Chatbot lead subtype")
    summary: dict[str, Any] = Field(
        default_factory=dict,
        description="Conversation summary sent with a CRM write",
    )
    missing_fields: list[str] = Field(
        default_factory=list,
        description="Required fields the workflow still needs",
    )

"""HTTP models for the chatbot service."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TurnRequest(BaseModel):
    """One inbound customer message for a single conversation turn."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "tenant_id": "tenant_123",
                "channel": "whatsapp",
                "phone_number": "+923001234567",
                "whatsapp_chat_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "message": "December mein Umrah karna hai.",
            }
        }
    )

    tenant_id: str = Field(
        ..., min_length=1, description="Tenant that owns the conversation"
    )
    channel: str = Field(
        ..., min_length=1, description="Inbound channel, such as whatsapp"
    )
    phone_number: str = Field(
        ..., min_length=1, description="Customer phone number on the channel"
    )
    whatsapp_chat_id: UUID = Field(
        ...,
        description="WhatsApp chat this turn belongs to. One engine conversation per chat.",
    )
    message: str = Field(..., min_length=1, description="Customer message text")
    conversation_id: Optional[UUID] = Field(
        None,
        description="Existing engine conversation id. The WhatsApp chat id is the lookup key.",
    )


class TurnResponse(BaseModel):
    """Reply for one completed turn."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "conversation_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "reply": "Which style of package do you want: catalog or custom?",
                "status": "clarify",
            }
        }
    )

    conversation_id: UUID = Field(..., description="Conversation this turn belongs to")
    reply: str = Field(
        ...,
        description="Customer-facing reply in the conversation language",
    )
    status: str = Field(
        ...,
        description="Workflow action for this turn, or accepted when the model fails.",
    )


class HandoffResponse(BaseModel):
    """Staff handoff result. The qualification row is kept."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "conversation_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "status": "human_handoff",
                "lead_id": "3fa85f64-5717-4562-b3fc-2c963f66afa7",
                "chatbot_active": False,
            }
        }
    )

    conversation_id: UUID = Field(..., description="Conversation handed to staff")
    status: str = Field(
        ...,
        description="human_handoff or completed",
    )
    lead_id: Optional[UUID] = Field(
        None,
        description="Lead created or already stored for this conversation",
    )
    chatbot_active: bool = Field(
        ...,
        description="False after handoff. True after the chat toggle resumes the bot.",
    )

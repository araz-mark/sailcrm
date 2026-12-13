"""Pydantic I/O models for dashboard chatbot testing."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TestingTurnRequest(BaseModel):
    """One staff-entered customer message for the chatbot engine."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "phone_number": "+923001234567",
                "whatsapp_chat_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "message": "December mein Umrah ka catalog package chahiye.",
                "conversation_id": None,
            }
        }
    )

    phone_number: str = Field(
        ...,
        min_length=1,
        max_length=32,
        description="Customer phone on the existing WhatsApp chat. A leading + is accepted.",
    )
    whatsapp_chat_id: UUID = Field(
        ...,
        description="Existing WhatsApp chat id. The chatbot conversation stays on this chat.",
    )
    message: str = Field(
        ...,
        min_length=1,
        max_length=4000,
        description="Text to send to the chatbot as the customer.",
    )
    conversation_id: Optional[UUID] = Field(
        None,
        description="Engine conversation id returned by an earlier test turn.",
    )

    @field_validator("phone_number")
    @classmethod
    def normalize_phone(cls, value: str) -> str:
        """Drop whitespace. The WhatsApp chat phone column is 20 characters."""
        phone = "".join(value.split())
        if not phone:
            raise ValueError("phone_number cannot be empty")
        if len(phone) > 20:
            raise ValueError("phone_number must be at most 20 characters")
        return phone

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        """Reject blank messages."""
        text = value.strip()
        if not text:
            raise ValueError("message cannot be empty")
        return text


class TestingResetRequest(BaseModel):
    """Identity of the WhatsApp chat whose test scenario should be cleared."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "phone_number": "+923001234567",
                "whatsapp_chat_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
            }
        }
    )

    phone_number: str = Field(
        ...,
        min_length=1,
        max_length=32,
        description="Customer phone on the existing WhatsApp chat. A leading + is accepted.",
    )
    whatsapp_chat_id: UUID = Field(
        ...,
        description="Existing WhatsApp chat id. The chat row itself is not deleted.",
    )

    @field_validator("phone_number")
    @classmethod
    def normalize_phone(cls, value: str) -> str:
        """Drop whitespace. The WhatsApp chat phone column is 20 characters."""
        phone = "".join(value.split())
        if not phone:
            raise ValueError("phone_number cannot be empty")
        if len(phone) > 20:
            raise ValueError("phone_number must be at most 20 characters")
        return phone


class TestingResetResponse(BaseModel):
    """Result of clearing one test scenario."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "tenant_id": "tenant_123",
                "whatsapp_chat_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "phone_number": "923001234567",
                "messages_deleted": 4,
                "engine_conversation_deleted": True,
            }
        }
    )

    tenant_id: str = Field(..., description="Tenant taken from the signed-in user")
    whatsapp_chat_id: UUID = Field(..., description="WhatsApp chat that was kept")
    phone_number: str = Field(..., description="Phone stored on that chat")
    messages_deleted: int = Field(..., description="WhatsApp messages removed for this chat")
    engine_conversation_deleted: bool = Field(
        ...,
        description="True when an engine conversation row was removed",
    )


class TestingTurnResponse(BaseModel):
    """Guarded chatbot reply for one test message."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "tenant_id": "tenant_123",
                "whatsapp_chat_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "conversation_id": "3fa85f64-5717-4562-b3fc-2c963f66afa7",
                "reply": "Which style of package do you want: catalog or custom?",
                "status": "clarify",
            }
        }
    )

    tenant_id: str = Field(..., description="Tenant taken from the signed-in user")
    whatsapp_chat_id: UUID = Field(
        ..., description="Chat the engine conversation is linked to"
    )
    conversation_id: UUID = Field(..., description="Engine conversation id")
    reply: str = Field(..., description="Customer-facing chatbot reply")
    status: str = Field(..., description="Workflow action for this turn")

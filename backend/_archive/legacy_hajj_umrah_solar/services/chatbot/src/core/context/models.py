"""In-memory view of one turn. This is not a database table."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from backend.services.chatbot.src.core.actor.models import ActorContext


@dataclass(frozen=True)
class TranscriptMessage:
    """One WhatsApp message used as recent history."""

    message_id: UUID
    content: str
    sender_type: str
    created_at: datetime | None


@dataclass
class ConversationContext:
    """State a later phase reads. Qualification is separate from the transcript."""

    conversation_id: UUID
    tenant_id: str
    whatsapp_chat_id: UUID
    phone_number: str
    channel: str
    status: str
    actor: ActorContext
    language: str | None = None
    qualification_fields: dict[str, Any] = field(default_factory=dict)
    missing_fields: list[Any] = field(default_factory=list)
    qualification_status: str = "qualifying"
    lead_type: str | None = None
    sub_type: str | None = None
    workflow_id: str | None = None
    workflow_status: str | None = None
    recent_messages: list[TranscriptMessage] = field(default_factory=list)
    latest_tool_result: dict[str, Any] | None = None
    summary: dict[str, Any] | None = None
    preferences: dict[str, Any] = field(default_factory=dict)

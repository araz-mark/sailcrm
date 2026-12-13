"""SQLAlchemy models for chatbot engine state.

WhatsApp message text stays on ``whatsapp_messages``. These tables store
qualification, workflow position, corrections, tool results, and summaries.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum as PyEnum
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.libs.contracts.models.base import Base
from backend.libs.contracts.models.lead import Lead  # noqa: F401
from backend.libs.contracts.models.mixins import (
    TenantScopedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)
from backend.libs.contracts.models.tenant import Tenant  # noqa: F401
from backend.libs.contracts.models.whatsAppChat import WhatsAppChat  # noqa: F401
from backend.libs.contracts.models.whatsAppMessage import WhatsAppMessage  # noqa: F401
from backend.services.chatbot.src.domain.enums import (
    ActorType,
    ConversationLanguage,
    ConversationStatus,
    PricingContext,
    QualificationStatus,
    WorkflowAction,
    WorkflowStatus,
)
from backend.services.chatbot.src.domain.knowledge import (  # noqa: F401
    KbChunk,
    KbDocument,
)


def _in_list(enum_cls: type[PyEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_cls)


def _check(column: str, enum_cls: type[PyEnum], name: str) -> CheckConstraint:
    return CheckConstraint(f"{column} IN ({_in_list(enum_cls)})", name=name)


class CreatedAtMixin:
    """Append-only timestamp."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ChatbotConversation(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """One engine row for one WhatsApp chat."""

    __tablename__ = "chatbot_conversations"
    __table_args__ = (
        _check("status", ConversationStatus, "ck_chatbot_conversations_status"),
        _check("actor_type", ActorType, "ck_chatbot_conversations_actor_type"),
        _check(
            "pricing_context",
            PricingContext,
            "ck_chatbot_conversations_pricing_context",
        ),
        CheckConstraint(
            f"language IS NULL OR language IN ({_in_list(ConversationLanguage)})",
            name="ck_chatbot_conversations_language",
        ),
        Index(
            "uq_chatbot_conversations_whatsapp_chat",
            "whatsapp_chat_id",
            unique=True,
        ),
        Index(
            "ix_chatbot_conversations_tenant_phone_status",
            "tenant_id",
            "phone_number",
            "status",
        ),
        Index(
            "ix_chatbot_conversations_tenant_status_updated",
            "tenant_id",
            "status",
            "updated_at",
            postgresql_ops={"updated_at": "DESC"},
        ),
        Index("ix_chatbot_conversations_tenant_lead", "tenant_id", "lead_id"),
    )

    whatsapp_chat_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("whatsapp_chats.id", ondelete="CASCADE"),
        nullable=False,
    )
    channel: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=text("'whatsapp'"),
    )
    phone_number: Mapped[str] = mapped_column(String(32), nullable=False)
    language: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=text("'active'"),
    )
    actor_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default=text("'client'"),
    )
    actor_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    pricing_context: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default=text("'client'"),
    )
    lead_id: Mapped[Optional[UUID]] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
    )


class ChatbotQualification(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin
):
    """Current inquiry for one conversation. Domain fields live in JSON."""

    __tablename__ = "chatbot_qualification"
    __table_args__ = (
        _check("status", QualificationStatus, "ck_chatbot_qualification_status"),
        Index("uq_chatbot_qualification_conversation", "conversation_id", unique=True),
        Index(
            "ix_chatbot_qualification_tenant_status_updated",
            "tenant_id",
            "status",
            "updated_at",
            postgresql_ops={"updated_at": "DESC"},
        ),
        Index(
            "ix_chatbot_qualification_tenant_lead_type",
            "tenant_id",
            "lead_type",
            "sub_type",
        ),
    )

    conversation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("chatbot_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    lead_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    sub_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    fields: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    missing_fields: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=text("'qualifying'"),
    )


class ChatbotFieldAudit(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin):
    """One accepted change to a qualification field."""

    __tablename__ = "chatbot_field_audit"
    __table_args__ = (
        Index(
            "ix_chatbot_field_audit_tenant_conversation_created",
            "tenant_id",
            "conversation_id",
            "created_at",
            postgresql_ops={"created_at": "DESC"},
        ),
    )

    conversation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("chatbot_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    whatsapp_message_id: Mapped[Optional[UUID]] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("whatsapp_messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    old_value: Mapped[Optional[Any]] = mapped_column(JSONB, nullable=True)
    new_value: Mapped[Optional[Any]] = mapped_column(JSONB, nullable=True)


class ChatbotWorkflowExecution(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin
):
    """Current workflow position for one conversation."""

    __tablename__ = "chatbot_workflow_executions"
    __table_args__ = (
        _check("status", WorkflowStatus, "ck_chatbot_workflow_executions_status"),
        CheckConstraint(
            f"last_action IS NULL OR last_action IN ({_in_list(WorkflowAction)})",
            name="ck_chatbot_workflow_executions_last_action",
        ),
        Index("uq_chatbot_workflow_conversation", "conversation_id", unique=True),
        Index(
            "ix_chatbot_workflow_tenant_status_updated",
            "tenant_id",
            "workflow_id",
            "status",
        ),
    )

    conversation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("chatbot_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    workflow_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=text("'running'"),
    )
    last_action: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    pause_reason: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class ChatbotToolExecution(
    Base, UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin
):
    """One backend tool call. This is not a copy of the chat bubble."""

    __tablename__ = "chatbot_tool_executions"
    __table_args__ = (
        Index(
            "ix_chatbot_tool_executions_tenant_conversation_created",
            "tenant_id",
            "conversation_id",
            "created_at",
            postgresql_ops={"created_at": "DESC"},
        ),
        Index(
            "ix_chatbot_tool_executions_tenant_tool_created",
            "tenant_id",
            "tool_name",
            "success",
            "created_at",
            postgresql_ops={"created_at": "DESC"},
        ),
    )

    conversation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("chatbot_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    whatsapp_message_id: Mapped[Optional[UUID]] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("whatsapp_messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class ChatbotSummary(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """Running structured summary for one conversation."""

    __tablename__ = "chatbot_summaries"
    __table_args__ = (
        Index("uq_chatbot_summaries_conversation", "conversation_id", unique=True),
        Index(
            "ix_chatbot_summaries_tenant_updated",
            "tenant_id",
            "updated_at",
            postgresql_ops={"updated_at": "DESC"},
        ),
    )

    conversation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("chatbot_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

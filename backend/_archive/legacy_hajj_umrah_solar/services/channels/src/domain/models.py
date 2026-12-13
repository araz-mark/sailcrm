"""ORM models for internal channel threads and messages."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.libs.contracts.models.base import Base
from backend.libs.contracts.models.mixins import AuditUserMixin, BaseTenantModel


class Channel(Base, BaseTenantModel, AuditUserMixin):
    """One internal communication thread per tenant lead."""

    __tablename__ = "channels"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("package_workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    package_option_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("package_options.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        server_default="#InternalChannels",
    )
    last_message_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    messages: Mapped[list["ChannelMessage"]] = relationship(
        back_populates="channel",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "lead_id",
            name="uq_internal_channels_tenant_lead",
        ),
        Index("ix_internal_channels_tenant_lead", "tenant_id", "lead_id"),
        Index("ix_internal_channels_tenant_workspace", "tenant_id", "workspace_id"),
        Index(
            "ix_internal_channels_tenant_last_message_at",
            "tenant_id",
            "last_message_at",
        ),
    )


class ChannelMessage(Base):
    """Durable message in an internal channel thread."""

    __tablename__ = "channel_messages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("tenants.tenant_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("channels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("package_workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    author_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    package_option_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("package_options.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    mentioned_roles: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        nullable=False,
        server_default=text("'{}'::text[]"),
    )
    mentioned_user_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)),
        nullable=False,
        server_default=text("'{}'::uuid[]"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    channel: Mapped["Channel"] = relationship(back_populates="messages")

    __table_args__ = (
        Index("ix_channel_messages_tenant_channel", "tenant_id", "channel_id"),
        Index("ix_channel_messages_channel_created_at", "channel_id", "created_at"),
        Index(
            "ix_channel_messages_channel_created_at_id",
            "channel_id",
            "created_at",
            "id",
        ),
        Index(
            "ix_channel_messages_tenant_lead_created_at",
            "tenant_id",
            "lead_id",
            "created_at",
        ),
        Index(
            "ix_channel_messages_tenant_workspace_created_at",
            "tenant_id",
            "workspace_id",
            "created_at",
        ),
    )

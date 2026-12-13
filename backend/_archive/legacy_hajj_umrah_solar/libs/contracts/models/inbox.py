"""SQLAlchemy contracts for omnichannel Team Inbox tables."""

from __future__ import annotations

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from .base import BaseModel


class ChannelAccount(BaseModel):
    """Messenger / Instagram connection credentials (WhatsApp stays in whatsapp_configs)."""

    __tablename__ = "channel_accounts"

    tenant_id = Column(String(50), nullable=False)
    channel = Column(String(20), nullable=False)
    provider = Column(String(32), nullable=False, default="gupshup")
    status = Column(String(20), nullable=False, default="disconnected")
    gupshup_app_id = Column(String(100), nullable=True)
    gupshup_api_key_enc = Column(Text, nullable=True)
    page_id = Column(String(64), nullable=False)
    page_access_token_enc = Column(Text, nullable=False)
    ig_business_id = Column(String(64), nullable=True)
    ig_username = Column(String(128), nullable=True)
    page_name = Column(String(255), nullable=True)
    webhook_verify_token = Column(String(255), nullable=True)
    webhook_secret_enc = Column(Text, nullable=True)
    webhook_url = Column(String(512), nullable=True)
    greeting_message = Column(String(160), nullable=True)
    persistent_menu = Column(JSONB, nullable=True)
    connected_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    settings = Column(JSONB, nullable=False, default=dict)

    __table_args__ = ({"extend_existing": True},)


class InboxConversation(BaseModel):
    """Team Inbox thread (WhatsApp / Messenger / Instagram)."""

    __tablename__ = "inbox_conversations"

    tenant_id = Column(String(50), nullable=False)
    channel = Column(String(20), nullable=False)
    channel_account_id = Column(UUID(as_uuid=True), ForeignKey("channel_accounts.id"), nullable=True)
    external_thread_key = Column(String(128), nullable=False)
    customer_display_name = Column(String(255), nullable=True)
    customer_handle = Column(String(255), nullable=True)
    customer_avatar_url = Column(String(1024), nullable=True)
    lead_id = Column(UUID(as_uuid=True), ForeignKey("leads.id"), nullable=True)
    assigned_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    status = Column(String(20), nullable=False, default="open")
    is_starred = Column(Boolean, nullable=False, default=False)
    is_bot_active = Column(Boolean, nullable=False, default=True)
    unread_count = Column(Integer, nullable=False, default=0)
    last_message_at = Column(DateTime(timezone=True), nullable=True)
    last_message_preview = Column(String(512), nullable=True)
    last_customer_message_at = Column(DateTime(timezone=True), nullable=True)
    session_window_expires_at = Column(DateTime(timezone=True), nullable=True)
    metadata_json = Column(JSONB, nullable=False, default=dict)

    __table_args__ = ({"extend_existing": True},)


class InboxMessage(BaseModel):
    """Inbound/outbound message stored for Team Inbox."""

    __tablename__ = "inbox_messages"

    tenant_id = Column(String(50), nullable=False)
    conversation_id = Column(UUID(as_uuid=True), ForeignKey("inbox_conversations.id"), nullable=False)
    channel = Column(String(20), nullable=False)
    lead_id = Column(UUID(as_uuid=True), ForeignKey("leads.id"), nullable=True)
    direction = Column(String(20), nullable=False)
    message_type = Column(String(32), nullable=False, default="text")
    sender_type = Column(String(20), nullable=False)
    sender_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    content = Column(Text, nullable=False, default="")
    external_id = Column(String(255), nullable=True)
    status = Column(String(20), nullable=False, default="received")
    metadata_json = Column(JSONB, nullable=False, default=dict)

    __table_args__ = ({"extend_existing": True},)

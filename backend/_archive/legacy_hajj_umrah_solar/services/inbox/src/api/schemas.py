"""Pydantic request/response models for Team Inbox APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


InboxChannel = Literal["whatsapp", "messenger", "instagram"]
InboxTab = Literal["unread", "all", "recent", "starred"]
InboxStatus = Literal["open", "pending", "resolved", "snoozed"]


class SessionWindowResponse(BaseModel):
    open: bool = Field(..., description="True when free-form replies are allowed")
    expires_at: Optional[datetime] = Field(
        None, description="UTC expiry of the 24h customer-care window"
    )


class InboxConversationResponse(BaseModel):
    id: UUID
    channel: InboxChannel
    customer_display_name: Optional[str] = None
    customer_handle: Optional[str] = None
    customer_avatar_url: Optional[str] = None
    lead_id: Optional[UUID] = None
    assigned_user_id: Optional[UUID] = None
    status: InboxStatus = "open"
    is_starred: bool = False
    unread_count: int = 0
    last_message_at: Optional[datetime] = None
    last_message_preview: Optional[str] = None
    session_window: SessionWindowResponse
    channel_connected: bool = True
    page_name: Optional[str] = None
    external_thread_key: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class InboxConversationsPageResponse(BaseModel):
    items: List[InboxConversationResponse]
    next_cursor: Optional[str] = None
    unread_total: int = 0


class InboxMessageResponse(BaseModel):
    id: UUID
    conversation_id: UUID
    channel: InboxChannel
    lead_id: Optional[UUID] = None
    direction: Literal["inbound", "outbound"]
    message_type: str = "text"
    sender_type: str = "customer"
    sender_user_id: Optional[UUID] = None
    content: str = ""
    external_id: Optional[str] = None
    status: str = "received"
    metadata_json: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class InboxMessagesPageResponse(BaseModel):
    items: List[InboxMessageResponse]
    has_older: bool = False


class SendInboxMessageRequest(BaseModel):
    content: str = Field("", description="Message body / caption")
    message_type: str = Field("text", description="text|image|document|audio|video")
    media_url: Optional[str] = None
    filename: Optional[str] = None
    caption: Optional[str] = None


class PatchInboxConversationRequest(BaseModel):
    is_starred: Optional[bool] = None
    status: Optional[InboxStatus] = None
    assigned_user_id: Optional[UUID] = None
    is_bot_active: Optional[bool] = None


class InboxChannelAccountResponse(BaseModel):
    channel: InboxChannel
    status: Literal["connected", "disconnected", "error", "pending"]
    page_name: Optional[str] = None
    page_id: Optional[str] = None
    ig_username: Optional[str] = None
    connected_at: Optional[datetime] = None

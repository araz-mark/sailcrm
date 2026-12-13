"""Pydantic I/O models for the channels service."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class GetOrCreateChannelRequest(BaseModel):
    """Optional context when opening a lead channel thread."""

    workspace_id: Optional[UUID] = Field(
        None,
        description="Package workspace linked to the lead (context only)",
    )
    package_option_id: Optional[UUID] = Field(
        None,
        description="Package option currently under discussion (context only)",
    )


class ChannelResponse(BaseModel):
    """Internal channel thread returned to CRM users."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(..., description="Channel UUID")
    tenant_id: str = Field(..., description="Tenant identifier")
    lead_id: UUID = Field(..., description="Lead this thread belongs to")
    workspace_id: Optional[UUID] = Field(None, description="Workspace context")
    package_option_id: Optional[UUID] = Field(
        None,
        description="Last package option context on the thread",
    )
    name: str = Field(..., description="Channel display name")
    last_message_at: Optional[datetime] = Field(
        None,
        description="Timestamp of the latest message",
    )
    created_by: Optional[UUID] = Field(None, description="Creator user id")
    updated_by: Optional[UUID] = Field(None, description="Last updater user id")
    created_at: datetime = Field(..., description="Created timestamp")
    updated_at: datetime = Field(..., description="Updated timestamp")


class CreateChannelMessageRequest(BaseModel):
    """Request body for posting a channel message."""

    body: str = Field(..., min_length=1, max_length=4000, description="Message text")
    package_option_id: Optional[UUID] = Field(
        None,
        description="Package option this message refers to",
    )

    @field_validator("body")
    @classmethod
    def strip_body(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("body cannot be empty")
        return stripped


class ChannelMessageResponse(BaseModel):
    """Single channel message."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(..., description="Message UUID")
    tenant_id: str = Field(..., description="Tenant identifier")
    channel_id: UUID = Field(..., description="Parent channel UUID")
    lead_id: UUID = Field(..., description="Lead UUID (denormalized)")
    workspace_id: Optional[UUID] = Field(None, description="Workspace UUID")
    author_user_id: UUID = Field(..., description="Author user UUID")
    body: str = Field(..., description="Message body")
    package_option_id: Optional[UUID] = Field(
        None,
        description="Package option referenced by this message",
    )
    mentioned_roles: List[str] = Field(
        default_factory=list,
        description="Role mentions parsed from the body",
    )
    mentioned_user_ids: List[UUID] = Field(
        default_factory=list,
        description="Resolved user ids for mentioned roles",
    )
    created_at: datetime = Field(..., description="Created timestamp")


class ListChannelMessagesResponse(BaseModel):
    """Paginated channel messages (oldest → newest within the page)."""

    items: List[ChannelMessageResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total messages in the channel")
    page: int = Field(..., description="Current page (1-based)")
    page_size: int = Field(..., description="Page size")
    has_more: bool = Field(..., description="Whether older messages remain")


class MentionableRole(BaseModel):
    """Role that can be @mentioned in InternalChannels."""

    role: str = Field(..., description="Role value used in @mentions")
    label: str = Field(..., description="Human-readable role label")


class MentionablesResponse(BaseModel):
    """Roles available for department pings."""

    roles: List[MentionableRole] = Field(default_factory=list)

"""Response shapes for the notification bell.

Flat snake_case like every other back-office payload; the frontend layer applies
its snake→camel transform, so consumers read ``unreadCount``, ``readAt`` and
``createdAt``.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class NotificationItem(BaseModel):
    """One bell entry."""

    id: str
    recipient_id: str
    kind: str
    title: str
    body: Optional[str] = None
    link: Optional[str] = None
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)
    read_at: Optional[datetime] = None
    created_at: datetime


class NotificationListResponse(BaseModel):
    """A page of the caller's own bell, plus the badge number."""

    items: List[NotificationItem]
    unread_count: int
    # Cursor for the next page (the oldest row returned). ``None`` when the
    # page was not full, i.e. there is nothing older.
    next_before: Optional[datetime] = None


class UnreadCountResponse(BaseModel):
    """Answer for the badge and for both mark-read routes."""

    unread_count: int

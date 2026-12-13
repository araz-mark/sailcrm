"""Notification bell routes.

Thin like the other back-office routers: the guard lives here, the queries live
in ``services/notification_service``, and the recipient is always the caller —
there is deliberately no ``recipient_id`` parameter, so one staff member can
never read or clear another's bell.

Every staff role may call these: the bell is a read surface, exactly like the
leads list.
"""

from datetime import datetime
from typing import Any, Dict, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from backend.libs.auth.permissions import UserRole, require_role
from backend.libs.common.logging import get_logger
from backend.services.notifications.src.api.schemas import (
    NotificationListResponse,
    UnreadCountResponse,
)
from backend.services.notifications.src.services import notification_service

logger = get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/notifications", tags=["Notifications"], redirect_slashes=False
)

_STAFF = require_role(UserRole.ADMIN, UserRole.EDITOR, UserRole.VIEWER)


@router.get("", response_model=NotificationListResponse, summary="List my notifications")
async def list_notifications(
    limit: int = Query(
        notification_service.DEFAULT_LIMIT,
        ge=1,
        le=notification_service.MAX_LIMIT,
        description="Page size (1-100)",
    ),
    before: Optional[datetime] = Query(
        None, description="Cursor: return entries older than this timestamp"
    ),
    unread_only: bool = Query(False, description="Only entries not yet read"),
    current_user: Dict[str, Any] = Depends(_STAFF),
) -> NotificationListResponse:
    """Newest first, for the signed-in staff member only."""
    result = await notification_service.list_notifications(
        current_user["user_id"],
        limit=limit,
        before=before,
        unread_only=unread_only,
    )
    return NotificationListResponse(**result)


@router.get(
    "/unread-count",
    response_model=UnreadCountResponse,
    summary="Unread notifications for the bell badge",
)
async def get_unread_count(
    current_user: Dict[str, Any] = Depends(_STAFF),
) -> UnreadCountResponse:
    """One index-only count. Cheap enough to poll when the socket is down."""
    count = await notification_service.unread_count(current_user["user_id"])
    return UnreadCountResponse(unread_count=count)


@router.post(
    "/read-all",
    response_model=UnreadCountResponse,
    summary="Mark every notification read",
)
async def mark_all_read(
    current_user: Dict[str, Any] = Depends(_STAFF),
) -> UnreadCountResponse:
    """Clear the badge in one statement."""
    await notification_service.mark_all_read(current_user["user_id"])
    return UnreadCountResponse(unread_count=0)


@router.post(
    "/{notification_id}/read",
    response_model=UnreadCountResponse,
    summary="Mark one notification read",
)
async def mark_read(
    notification_id: UUID,
    current_user: Dict[str, Any] = Depends(_STAFF),
) -> UnreadCountResponse:
    """Mark one entry read and answer the badge value afterwards.

    A missing or already-read id is a stale client (another tab got there
    first), not an error: the answer is still this caller's current badge.
    """
    await notification_service.mark_read(current_user["user_id"], str(notification_id))
    count = await notification_service.unread_count(current_user["user_id"])
    return UnreadCountResponse(unread_count=count)

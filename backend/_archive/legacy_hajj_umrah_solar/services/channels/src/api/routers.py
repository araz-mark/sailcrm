"""HTTP routes for internal department channels."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.libs.auth.permissions import UserRole, get_current_user, require_role
from backend.libs.common.exceptions import ErrorCode
from backend.libs.common.logging import get_logger
from backend.libs.db.session import get_db_session
from backend.services.channels.src.api.schemas import (
    ChannelMessageResponse,
    ChannelResponse,
    CreateChannelMessageRequest,
    GetOrCreateChannelRequest,
    ListChannelMessagesResponse,
    MentionablesResponse,
)
from backend.services.channels.src.base.exceptions import (
    ChannelException,
    ChannelNotFoundException,
    LeadNotFoundException,
    PackageOptionNotFoundException,
    ValidationException,
    WorkspaceNotFoundException,
)
from backend.services.channels.src.services.channel_service import ChannelService

logger = get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/channels",
    tags=["Channels"],
    redirect_slashes=False,
)

_CHANNELS_ACCESS = require_role(
    UserRole.ADMIN,
    UserRole.SUPERADMIN,
    UserRole.SALES_MANAGER,
    UserRole.SUPPORT_MANAGER,
    UserRole.SALES_USER,
    UserRole.SUPPORT_USER,
    UserRole.TICKETING_USER,
    UserRole.BOOKING_USER,
    UserRole.ACCOUNTANT,
)


def _map_channel_exception(exc: ChannelException) -> HTTPException:
    if isinstance(
        exc,
        (
            ChannelNotFoundException,
            LeadNotFoundException,
            PackageOptionNotFoundException,
            WorkspaceNotFoundException,
        ),
    ):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(exc, ValidationException):
        code = status.HTTP_422_UNPROCESSABLE_ENTITY
    else:
        code = status.HTTP_400_BAD_REQUEST
    return HTTPException(status_code=code, detail=str(exc))


def get_channel_service(
    session: AsyncSession = Depends(get_db_session),
    current_user: dict = Depends(get_current_user),
) -> ChannelService:
    """Build a tenant-scoped ChannelService from auth + DB session."""
    return ChannelService(
        db=session,
        tenant_id=current_user["tenant_id"],
        user_id=UUID(str(current_user["user_id"])),
    )


@router.get(
    "/mentionables",
    response_model=MentionablesResponse,
    summary="List mentionable roles",
    description="Roles that can be @mentioned in #InternalChannels.",
)
async def list_mentionables(
    service: ChannelService = Depends(get_channel_service),
    _authorized: dict = Depends(_CHANNELS_ACCESS),
) -> MentionablesResponse:
    """Return mentionable department roles."""
    return service.list_mentionables()


@router.post(
    "/by-lead/{lead_id}",
    response_model=ChannelResponse,
    summary="Get or create lead channel",
    description=(
        "Return the unique InternalChannels thread for a lead "
        "(tenant_id + lead_id). Creates the thread on first open."
    ),
)
async def get_or_create_channel(
    lead_id: UUID,
    payload: GetOrCreateChannelRequest | None = None,
    service: ChannelService = Depends(get_channel_service),
    _authorized: dict = Depends(_CHANNELS_ACCESS),
) -> ChannelResponse:
    """Get or create the channel thread for a lead."""
    try:
        return await service.get_or_create_channel(lead_id, payload)
    except ChannelException as exc:
        raise _map_channel_exception(exc) from exc
    except Exception as exc:
        logger.error("Error get-or-create channel lead=%s: %s", lead_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to open channel",
            },
        ) from exc


@router.get(
    "/{channel_id}",
    response_model=ChannelResponse,
    summary="Get channel",
    description="Fetch one internal channel thread by id.",
)
async def get_channel(
    channel_id: UUID,
    service: ChannelService = Depends(get_channel_service),
    _authorized: dict = Depends(_CHANNELS_ACCESS),
) -> ChannelResponse:
    """Fetch a channel by id."""
    try:
        return await service.get_channel(channel_id)
    except ChannelException as exc:
        raise _map_channel_exception(exc) from exc
    except Exception as exc:
        logger.error("Error getting channel %s: %s", channel_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to get channel",
            },
        ) from exc


@router.get(
    "/{channel_id}/messages",
    response_model=ListChannelMessagesResponse,
    summary="List channel messages",
    description=(
        "List recent InternalChannels messages (last 30 days by default). "
        "Pass ``before`` to load older messages from the database."
    ),
)
async def list_channel_messages(
    channel_id: UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    before: Optional[datetime] = Query(
        None,
        description="ISO timestamp — return messages older than this (not cached)",
    ),
    service: ChannelService = Depends(get_channel_service),
    _authorized: dict = Depends(_CHANNELS_ACCESS),
) -> ListChannelMessagesResponse:
    """List messages for a channel."""
    try:
        return await service.list_messages(
            channel_id,
            page=page,
            page_size=page_size,
            before=before,
        )
    except ChannelException as exc:
        raise _map_channel_exception(exc) from exc
    except Exception as exc:
        logger.error(
            "Error listing channel messages %s: %s",
            channel_id,
            exc,
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to list channel messages",
            },
        ) from exc


@router.post(
    "/{channel_id}/messages",
    response_model=ChannelMessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Send channel message",
    description=(
        "Post a message to #InternalChannels. "
        "Supports role mentions such as @ticketing_user."
    ),
)
async def send_channel_message(
    channel_id: UUID,
    payload: CreateChannelMessageRequest,
    service: ChannelService = Depends(get_channel_service),
    _authorized: dict = Depends(_CHANNELS_ACCESS),
) -> ChannelMessageResponse:
    """Send a message in a channel thread."""
    try:
        return await service.send_message(channel_id, payload)
    except ChannelException as exc:
        raise _map_channel_exception(exc) from exc
    except Exception as exc:
        logger.error(
            "Error sending channel message %s: %s",
            channel_id,
            exc,
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to send channel message",
            },
        ) from exc

"""HTTP routes for the omnichannel Team Inbox."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response

from backend.libs.auth.permissions import get_current_user
from backend.libs.common.logging import get_logger
from backend.services.inbox.src.api import schemas
from backend.services.inbox.src.services.inbox_service import get_inbox_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/inbox", tags=["Inbox"], redirect_slashes=False)


def _user_uuid(current_user: dict) -> UUID:
    return UUID(str(current_user["user_id"]))


@router.get(
    "/conversations",
    response_model=schemas.InboxConversationsPageResponse,
    summary="List Team Inbox conversations",
    description=(
        "Returns conversations visible to the caller (same assignee RBAC as leads). "
        "Lazy-backfills WhatsApp chats from ``whatsapp_chats``."
    ),
)
async def list_conversations(
    tab: schemas.InboxTab = Query("unread"),
    channel: Optional[str] = Query(
        None, description="whatsapp|messenger|instagram|all"
    ),
    assigned_to: str = Query("all", description="all|me|<user uuid> (still scoped by RBAC)"),
    days: int = Query(10, ge=1, le=90),
    limit: int = Query(50, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
) -> schemas.InboxConversationsPageResponse:
    service = get_inbox_service()
    try:
        page = await service.list_conversations(
            tenant_id=current_user["tenant_id"],
            current_user=current_user,
            tab=tab,
            channel=channel,
            assigned_to=assigned_to,
            days=days,
            limit=limit,
        )
        return schemas.InboxConversationsPageResponse(**page)
    except Exception as exc:
        logger.error("inbox.list_conversations.failed: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list conversations",
        ) from exc


@router.get(
    "/conversations/{conversation_id}",
    response_model=schemas.InboxConversationResponse,
    summary="Get conversation header",
)
async def get_conversation(
    conversation_id: UUID,
    current_user: dict = Depends(get_current_user),
) -> schemas.InboxConversationResponse:
    service = get_inbox_service()
    detail = await service.get_conversation(
        tenant_id=current_user["tenant_id"],
        conversation_id=conversation_id,
        current_user=current_user,
    )
    if detail is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return schemas.InboxConversationResponse(**detail)


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=schemas.InboxMessagesPageResponse,
    summary="List conversation messages",
    description="Lazy-backfills WhatsApp messages when the inbox thread is empty.",
)
async def list_messages(
    conversation_id: UUID,
    before: Optional[datetime] = Query(
        None, description="Return messages older than this timestamp"
    ),
    limit: int = Query(50, ge=1, le=200),
    current_user: dict = Depends(get_current_user),
) -> schemas.InboxMessagesPageResponse:
    service = get_inbox_service()
    conv = await service.get_conversation(
        tenant_id=current_user["tenant_id"],
        conversation_id=conversation_id,
        current_user=current_user,
    )
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    page = await service.list_messages(
        tenant_id=current_user["tenant_id"],
        conversation_id=conversation_id,
        before=before,
        limit=limit,
    )
    return schemas.InboxMessagesPageResponse(**page)


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=schemas.InboxMessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Send inbox message",
    description="WhatsApp sends reuse WhatsAppService (whatsapp_* + dual-write).",
)
async def send_message(
    conversation_id: UUID,
    body: schemas.SendInboxMessageRequest,
    current_user: dict = Depends(get_current_user),
) -> schemas.InboxMessageResponse:
    service = get_inbox_service()
    try:
        saved = await service.send_message(
            tenant_id=current_user["tenant_id"],
            user_id=_user_uuid(current_user),
            conversation_id=conversation_id,
            content=body.content,
            message_type=body.message_type,
            media_url=body.media_url,
            filename=body.filename,
            caption=body.caption,
            current_user=current_user,
        )
        return schemas.InboxMessageResponse(**saved)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("inbox.send_message.failed: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send message",
        ) from exc


@router.post(
    "/conversations/{conversation_id}/read",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Mark conversation as read",
)
async def mark_read(
    conversation_id: UUID,
    current_user: dict = Depends(get_current_user),
) -> Response:
    service = get_inbox_service()
    await service.mark_read(
        tenant_id=current_user["tenant_id"],
        conversation_id=conversation_id,
        current_user=current_user,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/conversations/{conversation_id}",
    response_model=schemas.InboxConversationResponse,
    summary="Update conversation (star / status / assign)",
)
async def patch_conversation(
    conversation_id: UUID,
    body: schemas.PatchInboxConversationRequest,
    current_user: dict = Depends(get_current_user),
) -> schemas.InboxConversationResponse:
    service = get_inbox_service()
    updated = await service.patch_conversation(
        tenant_id=current_user["tenant_id"],
        conversation_id=conversation_id,
        is_starred=body.is_starred,
        status=body.status,
        assigned_user_id=body.assigned_user_id,
        is_bot_active=body.is_bot_active,
        current_user=current_user,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return schemas.InboxConversationResponse(**updated)


@router.get(
    "/channels",
    response_model=List[schemas.InboxChannelAccountResponse],
    summary="List connected messaging channels",
)
async def list_channels(
    current_user: dict = Depends(get_current_user),
) -> List[schemas.InboxChannelAccountResponse]:
    service = get_inbox_service()
    items = await service.list_channels(tenant_id=current_user["tenant_id"])
    return [schemas.InboxChannelAccountResponse(**item) for item in items]


# Alias for gateway re-export consistency
inbox_router = router

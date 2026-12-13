"""HTTP routes for dashboard chatbot testing."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.libs.auth.permissions import require_admin
from backend.services.chatbot_testing.src.api.dependencies import get_testing_service
from backend.services.chatbot_testing.src.api.schemas import (
    TestingResetRequest,
    TestingResetResponse,
    TestingTurnRequest,
    TestingTurnResponse,
)
from backend.services.chatbot_testing.src.base.exceptions import ChatbotTestingError
from backend.services.chatbot_testing.src.services.testing_service import (
    ChatbotTestingService,
)

router = APIRouter(
    prefix="/api/v1/chatbot-testing",
    tags=["Chatbot testing"],
    redirect_slashes=False,
)


@router.post(
    "/turns",
    response_model=TestingTurnResponse,
    summary="Send a test message to the chatbot",
    description=(
        "Run one customer message through the Umrah chatbot for an existing "
        "WhatsApp chat in the signed-in tenant. The phone may include a plus; "
        "it is matched to the number already stored on that chat. "
        "The reply is returned here and is not sent on WhatsApp."
    ),
)
async def send_test_turn(
    payload: TestingTurnRequest,
    current_user: dict = Depends(require_admin),
    service: ChatbotTestingService = Depends(get_testing_service),
) -> TestingTurnResponse:
    """Qualify one test message and return the guarded reply."""
    tenant_id = str(current_user["tenant_id"])
    try:
        result = await service.send_turn(
            tenant_id=tenant_id,
            phone_number=payload.phone_number,
            whatsapp_chat_id=payload.whatsapp_chat_id,
            message=payload.message,
            conversation_id=payload.conversation_id,
        )
    except ChatbotTestingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_dict()) from exc
    return TestingTurnResponse(
        tenant_id=result.tenant_id,
        whatsapp_chat_id=result.whatsapp_chat_id,
        conversation_id=result.conversation_id,
        reply=result.reply,
        status=result.status,
    )


@router.post(
    "/reset",
    response_model=TestingResetResponse,
    summary="Reset a chatbot test scenario",
    description=(
        "Delete the engine conversation and the WhatsApp messages for this chat. "
        "The WhatsApp chat row and phone number stay, so the same ids can start "
        "a new scenario."
    ),
)
async def reset_test_scenario(
    payload: TestingResetRequest,
    current_user: dict = Depends(require_admin),
    service: ChatbotTestingService = Depends(get_testing_service),
) -> TestingResetResponse:
    """Clear one test conversation without removing the WhatsApp chat."""
    tenant_id = str(current_user["tenant_id"])
    try:
        result = await service.reset_scenario(
            tenant_id=tenant_id,
            phone_number=payload.phone_number,
            whatsapp_chat_id=payload.whatsapp_chat_id,
        )
    except ChatbotTestingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.to_dict()) from exc
    return TestingResetResponse(
        tenant_id=result.tenant_id,
        whatsapp_chat_id=result.whatsapp_chat_id,
        phone_number=result.phone_number,
        messages_deleted=result.messages_deleted,
        engine_conversation_deleted=result.engine_conversation_deleted,
    )

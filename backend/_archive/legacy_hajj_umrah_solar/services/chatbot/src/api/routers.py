"""HTTP routes for the Umrah chatbot service."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends

from backend.libs.auth.permissions import get_current_user
from backend.services.chatbot.src.api.dependencies import (
    get_conversation_service,
    get_event_publisher,
    get_handoff_service,
    get_orchestrator,
    get_response_generator,
)
from backend.services.chatbot.src.api.schemas import (
    HandoffResponse,
    TurnRequest,
    TurnResponse,
)
from backend.services.chatbot.src.core.conversation.service import ConversationService
from backend.services.chatbot.src.core.events.publisher import EventPublisher
from backend.services.chatbot.src.core.events.turn import run_customer_turn
from backend.services.chatbot.src.core.handoff.models import HandoffCause
from backend.services.chatbot.src.core.handoff.service import HandoffService
from backend.services.chatbot.src.core.orchestration.orchestrator import Orchestrator
from backend.services.chatbot.src.core.response.generator import ResponseGenerator

router = APIRouter(prefix="/api/v1/chatbot", tags=["Chatbot"], redirect_slashes=False)


@router.post(
    "/turns",
    response_model=TurnResponse,
    summary="Run one conversation turn",
    description=(
        "Load or create the engine conversation, run the orchestrator for this "
        "message, and return one guarded reply in the customer's language. "
        "The message text stays on whatsapp_messages."
    ),
)
async def accept_turn(
    payload: TurnRequest,
    service: ConversationService = Depends(get_conversation_service),
    orchestrator: Orchestrator = Depends(get_orchestrator),
    generator: ResponseGenerator = Depends(get_response_generator),
    events: EventPublisher = Depends(get_event_publisher),
) -> TurnResponse:
    """Qualify one customer message and return the guarded reply."""
    completed = await run_customer_turn(
        tenant_id=payload.tenant_id,
        channel=payload.channel,
        phone_number=payload.phone_number,
        whatsapp_chat_id=payload.whatsapp_chat_id,
        message=payload.message,
        conversation_id=payload.conversation_id,
        service=service,
        orchestrator=orchestrator,
        generator=generator,
        events=events,
    )
    return TurnResponse(
        conversation_id=completed.conversation_id,
        reply=completed.reply,
        status=completed.status,
    )


@router.post(
    "/conversations/{conversation_id}/handoff",
    response_model=HandoffResponse,
    summary="Hand a conversation to staff",
    description=(
        "Force the same transition as a customer request for a person. "
        "The bot is turned off for this chat, a lead is created when one "
        "does not exist, and the qualification already collected is kept."
    ),
)
async def force_handoff(
    conversation_id: UUID,
    current_user: dict = Depends(get_current_user),
    handoff: HandoffService = Depends(get_handoff_service),
) -> HandoffResponse:
    """Staff inbox action. The tenant comes from the user token."""
    outcome = await handoff.apply(
        tenant_id=str(current_user["tenant_id"]),
        conversation_id=conversation_id,
        cause=HandoffCause.STAFF,
        intent=HandoffCause.STAFF.value,
    )
    return HandoffResponse(
        conversation_id=conversation_id,
        status=outcome.status,
        lead_id=outcome.lead_id,
        chatbot_active=outcome.chatbot_active,
    )

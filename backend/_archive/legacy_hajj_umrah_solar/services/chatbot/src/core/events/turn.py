"""Run one customer turn and record the section 63.1 stages."""

from __future__ import annotations

import time
from dataclasses import dataclass
from uuid import UUID

from backend.services.chatbot.src.core.conversation.service import ConversationService
from backend.services.chatbot.src.core.events.models import ChatbotEvent
from backend.services.chatbot.src.core.events.publisher import EventPublisher
from backend.services.chatbot.src.core.events.trace import (
    ACTOR_RESOLVED,
    CONVERSATION_LOADED,
    MEMORY_LOADED,
    TURN_PERSISTED,
    TURN_RECEIVED,
    TurnTrace,
    log_turn,
)
from backend.services.chatbot.src.core.events.turn_log import (
    begin_llm_capture,
    record_turn,
    take_llm_calls,
)
from backend.services.chatbot.src.core.orchestration.orchestrator import Orchestrator
from backend.services.chatbot.src.core.response.generator import ResponseGenerator


@dataclass(frozen=True)
class CompletedTurn:
    """Reply and trace for one inbound message."""

    conversation_id: UUID
    reply: str
    status: str
    trace: TurnTrace


async def run_customer_turn(
    *,
    tenant_id: str,
    channel: str,
    phone_number: str,
    whatsapp_chat_id: UUID,
    message: str,
    conversation_id: UUID | None,
    service: ConversationService,
    orchestrator: Orchestrator,
    generator: ResponseGenerator,
    events: EventPublisher | None = None,
) -> CompletedTurn:
    """Load the conversation, qualify the message, and return the guarded reply."""
    started = time.perf_counter()
    trace = TurnTrace()
    trace.mark(TURN_RECEIVED)
    trace.tenant_id = tenant_id
    trace.channel = channel
    trace.phone_number = phone_number
    trace.whatsapp_chat_id = str(whatsapp_chat_id)
    trace.user_message = message
    begin_llm_capture()
    try:
        context = await service.open_turn(
            tenant_id=tenant_id,
            whatsapp_chat_id=whatsapp_chat_id,
            channel=channel,
            phone_number=phone_number,
            conversation_id=conversation_id,
        )
        trace.mark(CONVERSATION_LOADED)
        trace.mark(ACTOR_RESOLVED)
        trace.conversation_id = context.conversation_id
        trace.actor_type = context.actor.actor_type.value
        if context.recent_messages:
            trace.message_id = context.recent_messages[0].message_id
        qualification = await service.load_qualification(
            context.tenant_id,
            context.conversation_id,
        )
        trace.mark(MEMORY_LOADED)
        trace.before = _qualification_view(qualification, context.language)
        if events is not None:
            await events.publish(
                ChatbotEvent.MESSAGE_RECEIVED,
                {
                    "tenant_id": context.tenant_id,
                    "conversation_id": str(context.conversation_id),
                    "actor_type": trace.actor_type,
                    "message_id": str(trace.message_id) if trace.message_id else None,
                },
            )
        result = await orchestrator.handle_turn(
            qualification,
            message=message,
            recent_messages=context.recent_messages,
            pricing_context=context.actor.pricing_context.value,
            trace=trace,
        )
        outcome = await generator.generate(
            actor=context.actor,
            qualification=qualification,
            result=result,
            message=message,
            recent_messages=context.recent_messages,
            stored_language=context.language,
            passages=list(result.passages),
            retrieval_failed=result.retrieval_failed,
            trace=trace,
        )
        if outcome.language is not None and outcome.language != context.language:
            await service.set_language(
                context.tenant_id,
                context.conversation_id,
                outcome.language,
            )
        trace.mark(TURN_PERSISTED)
        trace.after = _qualification_view(qualification, outcome.language)
        trace.bot_reply = outcome.reply
        trace.language = outcome.language
        trace.status = result.action or "accepted"
        return CompletedTurn(
            conversation_id=context.conversation_id,
            reply=outcome.reply,
            status=trace.status,
            trace=trace,
        )
    except Exception as exc:
        trace.error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        trace.llm_calls = take_llm_calls()
        trace.latency_ms = int((time.perf_counter() - started) * 1000)
        log_turn(trace)
        record_turn(trace)


def _qualification_view(qualification: object, language: str | None) -> dict[str, object]:
    """Fields the journal shows before and after the turn."""
    fields = getattr(qualification, "fields", None) or {}
    missing = getattr(qualification, "missing_fields", None) or []
    return {
        "lead_type": getattr(qualification, "lead_type", None),
        "sub_type": getattr(qualification, "sub_type", None),
        "status": getattr(qualification, "status", None),
        "language": language,
        "fields": dict(fields),
        "missing_fields": list(missing),
    }

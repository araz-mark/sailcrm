"""Build the turn context from stored engine state and WhatsApp history."""

from __future__ import annotations

from backend.services.chatbot.src.core.actor.models import ActorContext
from backend.services.chatbot.src.core.context.models import (
    ConversationContext,
    TranscriptMessage,
)
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.domain.models import ChatbotConversation


class ContextService:
    """Assemble one ConversationContext. It does not call a model."""

    def __init__(self, memory: MemoryService) -> None:
        self._memory = memory

    async def load(
        self,
        conversation: ChatbotConversation,
        actor: ActorContext,
    ) -> ConversationContext:
        """Load memory for this conversation and copy it into the turn context."""
        loaded = await self._memory.load(
            conversation.tenant_id,
            conversation.id,
            conversation.whatsapp_chat_id,
        )
        qualification = loaded.qualification
        workflow = loaded.workflow
        latest_tool = (
            loaded.latest_tool.result if loaded.latest_tool is not None else None
        )
        summary = loaded.summary.summary if loaded.summary is not None else None
        return ConversationContext(
            conversation_id=conversation.id,
            tenant_id=conversation.tenant_id,
            whatsapp_chat_id=conversation.whatsapp_chat_id,
            phone_number=conversation.phone_number,
            channel=conversation.channel,
            status=conversation.status,
            actor=actor,
            language=conversation.language,
            qualification_fields=dict(qualification.fields)
            if qualification is not None
            else {},
            missing_fields=list(qualification.missing_fields)
            if qualification is not None
            else [],
            qualification_status=(
                qualification.status if qualification is not None else "qualifying"
            ),
            lead_type=qualification.lead_type if qualification is not None else None,
            sub_type=qualification.sub_type if qualification is not None else None,
            workflow_id=workflow.workflow_id if workflow is not None else None,
            workflow_status=workflow.status if workflow is not None else None,
            recent_messages=[
                TranscriptMessage(
                    message_id=message.id,
                    content=message.content,
                    sender_type=str(message.sender_type),
                    created_at=message.created_at,
                )
                for message in loaded.recent_messages
            ],
            latest_tool_result=latest_tool,
            summary=summary,
            preferences=dict(loaded.preferences),
        )

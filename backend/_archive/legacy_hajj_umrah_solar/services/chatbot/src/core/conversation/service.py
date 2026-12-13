"""Open or reuse the engine conversation for one WhatsApp chat."""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError

from backend.services.chatbot.src.base.exceptions import ConversationNotFoundError
from backend.services.chatbot.src.core.actor.models import ActorContext
from backend.services.chatbot.src.core.actor.resolver import (
    ActorResolver,
    ClientActorResolver,
)
from backend.services.chatbot.src.core.context.models import ConversationContext
from backend.services.chatbot.src.core.context.service import ContextService
from backend.services.chatbot.src.core.events.models import ChatbotEvent
from backend.services.chatbot.src.core.events.publisher import EventPublisher
from backend.services.chatbot.src.core.conversation.repository import (
    ConversationRepository,
)
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.domain.enums import ConversationStatus
from backend.services.chatbot.src.domain.models import (
    ChatbotConversation,
    ChatbotQualification,
)


class ConversationService:
    """Get-or-create by tenant and WhatsApp chat. Message text stays on WhatsApp."""

    def __init__(
        self,
        conversations: ConversationRepository,
        memory: MemoryService,
        context: ContextService,
        resolver: ActorResolver | None = None,
        events: EventPublisher | None = None,
    ) -> None:
        self._conversations = conversations
        self._memory = memory
        self._context = context
        self._resolver = resolver or ClientActorResolver()
        self._events = events

    async def open_turn(
        self,
        *,
        tenant_id: str,
        whatsapp_chat_id: UUID,
        channel: str,
        phone_number: str,
        conversation_id: UUID | None = None,
    ) -> ConversationContext:
        """Load the engine row for this chat, or create one, then return its context.

        A closed row is reopened. The unique WhatsApp chat link does not allow a
        second conversation for the same chat. When another turn inserts that
        row first, this turn continues on the saved conversation.
        """
        actor = self._resolver.resolve_actor(tenant_id, phone_number)
        existing = await self._conversations.get_by_whatsapp_chat(
            tenant_id, whatsapp_chat_id
        )
        if existing is None:
            try:
                conversation = await self._create(
                    tenant_id, whatsapp_chat_id, channel, phone_number, actor
                )
            except IntegrityError:
                existing = await self._conversations.get_by_whatsapp_chat(
                    tenant_id, whatsapp_chat_id
                )
                if existing is None:
                    raise
                conversation = await self._prepare_existing(
                    existing,
                    tenant_id=tenant_id,
                    conversation_id=conversation_id,
                    actor=actor,
                    channel=channel,
                    phone_number=phone_number,
                )
                await self._memory.ensure_qualification(conversation)
            else:
                await self._memory.ensure_qualification(conversation)
        else:
            conversation = await self._prepare_existing(
                existing,
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                actor=actor,
                channel=channel,
                phone_number=phone_number,
            )
        return await self._context.load(conversation, actor)

    async def set_language(
        self,
        tenant_id: str,
        conversation_id: UUID,
        language: str,
    ) -> None:
        """Persist the detected language on this tenant's conversation."""
        await self._conversations.set_language(tenant_id, conversation_id, language)

    async def load_qualification(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotQualification:
        """Return the inquiry row opened for this turn."""
        qualification = await self._memory.get_qualification(tenant_id, conversation_id)
        if qualification is None:
            raise ConversationNotFoundError(str(conversation_id), tenant_id=tenant_id)
        return qualification

    async def _create(
        self,
        tenant_id: str,
        whatsapp_chat_id: UUID,
        channel: str,
        phone_number: str,
        actor: ActorContext,
    ) -> ChatbotConversation:
        conversation = ChatbotConversation(
            id=uuid4(),
            tenant_id=tenant_id,
            whatsapp_chat_id=whatsapp_chat_id,
            channel=channel,
            phone_number=phone_number,
            status=ConversationStatus.ACTIVE.value,
            actor_type=actor.actor_type.value,
            actor_id=actor.actor_id,
            pricing_context=actor.pricing_context.value,
        )
        stored = await self._conversations.add(conversation)
        if self._events is not None:
            await self._events.publish(
                ChatbotEvent.CONVERSATION_STARTED,
                {
                    "tenant_id": tenant_id,
                    "conversation_id": str(stored.id),
                },
            )
        return stored

    async def _prepare_existing(
        self,
        conversation: ChatbotConversation,
        *,
        tenant_id: str,
        conversation_id: UUID | None,
        actor: ActorContext,
        channel: str,
        phone_number: str,
    ) -> ChatbotConversation:
        """Continue one chat that already has an engine row."""
        if conversation_id is not None and conversation.id != conversation_id:
            raise ConversationNotFoundError(str(conversation_id), tenant_id=tenant_id)
        self._apply_actor(conversation, actor, channel, phone_number)
        if conversation.status == ConversationStatus.CLOSED.value:
            conversation.status = ConversationStatus.ACTIVE.value
            await self._memory.reset_qualification(conversation)
        await self._conversations.flush()
        return conversation

    @staticmethod
    def _apply_actor(
        conversation: ChatbotConversation,
        actor: ActorContext,
        channel: str,
        phone_number: str,
    ) -> None:
        conversation.channel = channel
        conversation.phone_number = phone_number
        conversation.actor_type = actor.actor_type.value
        conversation.actor_id = actor.actor_id
        conversation.pricing_context = actor.pricing_context.value

"""Phase 3: one engine conversation per WhatsApp chat, with no model call."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from backend.services.chatbot.src.base.exceptions import ConversationNotFoundError
from backend.services.chatbot.src.core.actor.models import ActorContext
from backend.services.chatbot.src.core.actor.resolver import resolve_actor
from backend.services.chatbot.src.core.context.service import ContextService
from backend.services.chatbot.src.core.conversation.service import ConversationService
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.domain.enums import (
    ActorType,
    ConversationStatus,
    PricingContext,
)
from backend.services.chatbot.src.domain.models import (
    ChatbotConversation,
    ChatbotQualification,
)


class _Conversations:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, UUID], ChatbotConversation] = {}

    async def get_by_whatsapp_chat(
        self,
        tenant_id: str,
        whatsapp_chat_id: UUID,
    ) -> ChatbotConversation | None:
        return self.rows.get((tenant_id, whatsapp_chat_id))

    async def add(self, conversation: ChatbotConversation) -> ChatbotConversation:
        self.rows[
            (conversation.tenant_id, conversation.whatsapp_chat_id)
        ] = conversation
        return conversation

    async def flush(self) -> None:
        return None


class _Memory:
    def __init__(self) -> None:
        self.qualifications: dict[tuple[str, UUID], ChatbotQualification] = {}

    async def get_qualification(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotQualification | None:
        row = self.qualifications.get((tenant_id, conversation_id))
        return row

    async def add_qualification(
        self, qualification: ChatbotQualification
    ) -> ChatbotQualification:
        self.qualifications[
            (qualification.tenant_id, qualification.conversation_id)
        ] = qualification
        return qualification

    async def flush(self) -> None:
        return None

    async def get_workflow(self, tenant_id: str, conversation_id: UUID) -> None:
        return None

    async def get_summary(self, tenant_id: str, conversation_id: UUID) -> None:
        return None

    async def list_tool_executions(self, tenant_id: str, conversation_id: UUID) -> list:
        return []

    async def list_recent_messages(
        self, tenant_id: str, chat_id: UUID, *, limit: int = 30
    ) -> list:
        return []


class _AgentResolver:
    def resolve_actor(self, tenant_id: str, phone_number: str) -> ActorContext:
        return ActorContext(
            actor_type=ActorType.AGENT,
            actor_id="agent_123",
            phone_number=phone_number,
            tenant_id=tenant_id,
            pricing_context=PricingContext.AGENT,
        )


def _service(
    resolver: object | None = None,
) -> tuple[ConversationService, _Conversations, _Memory]:
    conversations = _Conversations()
    memory_repo = _Memory()
    memory = MemoryService(memory_repo)  # type: ignore[arg-type]
    service = ConversationService(
        conversations,  # type: ignore[arg-type]
        memory,
        ContextService(memory),
        resolver,  # type: ignore[arg-type]
    )
    return service, conversations, memory_repo


@pytest.mark.asyncio
async def test_second_turn_reuses_the_same_whatsapp_chat() -> None:
    service, _, _ = _service()
    chat_id = uuid4()
    first = await service.open_turn(
        tenant_id="tenant-a",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="+923001234567",
    )
    second = await service.open_turn(
        tenant_id="tenant-a",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="+923001234567",
    )

    assert first.conversation_id == second.conversation_id
    assert second.qualification_fields == {}
    assert second.qualification_status == "qualifying"
    assert second.actor.actor_type == ActorType.CLIENT
    assert second.actor.pricing_context == PricingContext.CLIENT


@pytest.mark.asyncio
async def test_same_chat_id_is_isolated_by_tenant() -> None:
    service, _, _ = _service()
    chat_id = uuid4()
    first = await service.open_turn(
        tenant_id="tenant-a",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="+923001234567",
    )
    second = await service.open_turn(
        tenant_id="tenant-b",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="+923001234567",
    )

    assert first.conversation_id != second.conversation_id


@pytest.mark.asyncio
async def test_closed_chat_reopens_the_same_row_with_a_fresh_qualification() -> None:
    service, conversations, memory = _service()
    chat_id = uuid4()
    opened = await service.open_turn(
        tenant_id="tenant-a",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="+923001234567",
    )
    row = conversations.rows[("tenant-a", chat_id)]
    row.status = ConversationStatus.CLOSED.value
    qualification = memory.qualifications[("tenant-a", opened.conversation_id)]
    qualification.fields = {"adults": 2}
    qualification.missing_fields = ["departure_city"]
    qualification.status = "complete"

    reopened = await service.open_turn(
        tenant_id="tenant-a",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="+923001234567",
    )

    assert reopened.conversation_id == opened.conversation_id
    assert reopened.status == ConversationStatus.ACTIVE.value
    assert reopened.qualification_fields == {}
    assert reopened.missing_fields == []
    assert reopened.qualification_status == "qualifying"
    assert len(conversations.rows) == 1


@pytest.mark.asyncio
async def test_agent_resolver_is_stored_without_a_client_branch() -> None:
    service, conversations, _ = _service(_AgentResolver())
    chat_id = uuid4()
    context = await service.open_turn(
        tenant_id="tenant-a",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="+923001234567",
    )
    row = conversations.rows[("tenant-a", chat_id)]

    assert context.actor.pricing_context == PricingContext.AGENT
    assert row.actor_type == ActorType.AGENT.value
    assert row.pricing_context == PricingContext.AGENT.value
    assert resolve_actor("tenant-a", "+923001234567").actor_type == ActorType.CLIENT


class _DuplicateChatInsert(_Conversations):
    """The other turn commits the chat row before this insert finishes."""

    def __init__(self, winner: ChatbotConversation) -> None:
        super().__init__()
        self.winner = winner
        self.inserts = 0

    async def add(self, conversation: ChatbotConversation) -> ChatbotConversation:
        self.inserts += 1
        self.rows[
            (self.winner.tenant_id, self.winner.whatsapp_chat_id)
        ] = self.winner
        raise IntegrityError(
            "duplicate chatbot conversation",
            "INSERT INTO chatbot_conversations",
            {},
            Exception("duplicate key value violates unique constraint"),
        )


def _winner(chat_id: UUID) -> ChatbotConversation:
    return ChatbotConversation(
        id=uuid4(),
        tenant_id="tenant-a",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="923001234567",
        status=ConversationStatus.ACTIVE.value,
        actor_type=ActorType.CLIENT.value,
        actor_id=None,
        pricing_context=PricingContext.CLIENT.value,
    )


@pytest.mark.asyncio
async def test_duplicate_chat_insert_continues_the_saved_conversation() -> None:
    chat_id = uuid4()
    winner = _winner(chat_id)
    conversations = _DuplicateChatInsert(winner)
    memory_repo = _Memory()
    memory = MemoryService(memory_repo)  # type: ignore[arg-type]
    service = ConversationService(
        conversations,  # type: ignore[arg-type]
        memory,
        ContextService(memory),
    )

    opened = await service.open_turn(
        tenant_id="tenant-a",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="+923001234567",
    )

    assert opened.conversation_id == winner.id
    assert conversations.inserts == 1
    assert len(conversations.rows) == 1
    assert ("tenant-a", winner.id) in memory_repo.qualifications


@pytest.mark.asyncio
async def test_integrity_error_without_a_saved_chat_still_fails() -> None:
    chat_id = uuid4()

    class _RejectedInsert(_Conversations):
        async def add(self, conversation: ChatbotConversation) -> ChatbotConversation:
            del conversation
            raise IntegrityError(
                "chat missing",
                "INSERT INTO chatbot_conversations",
                {},
                Exception("violates foreign key constraint"),
            )

    conversations = _RejectedInsert()
    memory_repo = _Memory()
    memory = MemoryService(memory_repo)  # type: ignore[arg-type]
    service = ConversationService(
        conversations,  # type: ignore[arg-type]
        memory,
        ContextService(memory),
    )

    with pytest.raises(IntegrityError):
        await service.open_turn(
            tenant_id="tenant-a",
            whatsapp_chat_id=chat_id,
            channel="whatsapp",
            phone_number="+923001234567",
        )


@pytest.mark.asyncio
async def test_reused_chat_rejects_a_different_conversation_id() -> None:
    service, _, _ = _service()
    chat_id = uuid4()
    opened = await service.open_turn(
        tenant_id="tenant-a",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="+923001234567",
    )

    with pytest.raises(ConversationNotFoundError):
        await service.open_turn(
            tenant_id="tenant-a",
            whatsapp_chat_id=chat_id,
            channel="whatsapp",
            phone_number="+923001234567",
            conversation_id=uuid4(),
        )

    assert opened.conversation_id is not None

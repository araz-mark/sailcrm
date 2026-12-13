"""Phase 2: engine tables stay tenant-scoped and do not copy WhatsApp text."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from backend.libs.contracts.models.base import Base
from backend.services.chatbot.src.core.conversation.repository import (
    ConversationRepository,
)
from backend.services.chatbot.src.core.memory.repository import MemoryRepository
from backend.services.chatbot.src.domain.models import (  # noqa: F401
    ChatbotConversation,
    ChatbotQualification,
)


def _compiled(stmt: object) -> str:
    compiled = stmt.compile(compile_kwargs={"literal_binds": True})
    return str(compiled)


@pytest.mark.asyncio
async def test_phone_lookup_is_limited_to_the_requested_tenant() -> None:
    session = AsyncMock()
    empty = MagicMock()
    empty.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=empty)
    repo = ConversationRepository(session)
    phone = "+923001234567"

    await repo.get_by_phone("tenant-a", phone)
    await repo.get_by_phone("tenant-b", phone)

    first_sql = _compiled(session.execute.await_args_list[0].args[0])
    second_sql = _compiled(session.execute.await_args_list[1].args[0])

    assert "tenant-a" in first_sql
    assert "tenant-b" not in first_sql
    assert phone in first_sql
    assert "tenant-b" in second_sql
    assert "tenant-a" not in second_sql


@pytest.mark.asyncio
async def test_conversation_id_lookup_includes_tenant() -> None:
    session = AsyncMock()
    empty = MagicMock()
    empty.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=empty)
    repo = ConversationRepository(session)
    conversation_id = uuid4()

    found = await repo.get_by_id("tenant-b", conversation_id)

    sql = _compiled(session.execute.await_args.args[0])
    assert found is None
    assert "tenant-b" in sql
    assert conversation_id.hex in sql


@pytest.mark.asyncio
async def test_recent_messages_read_whatsapp_messages_for_tenant_and_chat() -> None:
    session = AsyncMock()
    empty = MagicMock()
    empty.scalars.return_value.all.return_value = []
    session.execute = AsyncMock(return_value=empty)
    repo = MemoryRepository(session)
    chat_id = uuid4()

    messages = await repo.list_recent_messages("tenant-a", chat_id, limit=10)

    sql = _compiled(session.execute.await_args.args[0]).lower()
    assert messages == []
    assert "whatsapp_messages" in sql
    assert "tenant-a" in sql
    assert "chat_id" in sql
    assert chat_id.hex in sql
    assert "chatbot_messages" not in sql


@pytest.mark.asyncio
async def test_conversation_insert_uses_a_savepoint() -> None:
    session = MagicMock()
    nested = AsyncMock()
    session.begin_nested.return_value = nested
    session.flush = AsyncMock()
    repo = ConversationRepository(session)
    conversation = ChatbotConversation(
        id=uuid4(),
        tenant_id="tenant-a",
        whatsapp_chat_id=uuid4(),
        channel="whatsapp",
        phone_number="923001234567",
        status="active",
        actor_type="client",
        actor_id=None,
        pricing_context="client",
    )

    stored = await repo.add(conversation)

    assert stored is conversation
    session.begin_nested.assert_called_once()
    session.add.assert_called_once_with(conversation)
    session.flush.assert_awaited_once()
    nested.__aenter__.assert_awaited()
    nested.__aexit__.assert_awaited()


def test_metadata_has_engine_tables_and_no_message_copy() -> None:
    names = set(Base.metadata.tables)
    assert "chatbot_conversations" in names
    assert "chatbot_qualification" in names
    assert "chatbot_field_audit" in names
    assert "chatbot_workflow_executions" in names
    assert "chatbot_tool_executions" in names
    assert "chatbot_summaries" in names
    assert "chatbot_messages" not in names

"""Phase 12 tenant isolation. SQL is compiled; no live database is required."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from backend.services.chatbot.src.core.conversation.repository import (
    ConversationRepository,
)
from backend.services.chatbot.src.core.memory.repository import MemoryRepository
from backend.services.chatbot.src.integrations.knowledge.client import (
    SqlKnowledgeClient,
    lexical_search_statement,
)


def _compiled(statement: object) -> str:
    compiled = statement.compile(compile_kwargs={"literal_binds": True})
    return str(compiled)


@pytest.mark.asyncio
async def test_scenario_17_tenant_isolation() -> None:
    """A tenant-a read does not include tenant-b, and a foreign chunk is dropped."""
    session = AsyncMock()
    empty = MagicMock()
    empty.scalar_one_or_none.return_value = None
    empty.scalars.return_value.all.return_value = []
    session.execute = AsyncMock(return_value=empty)

    conversations = ConversationRepository(session)
    conversation_id = uuid4()
    await conversations.get_by_id("tenant-a", conversation_id)
    conversation_sql = _compiled(session.execute.await_args.args[0])
    assert "tenant-a" in conversation_sql
    assert "tenant-b" not in conversation_sql

    memory = MemoryRepository(session)
    chat_id = uuid4()
    await memory.list_recent_messages("tenant-a", chat_id, limit=10)
    message_sql = _compiled(session.execute.await_args.args[0])
    assert "tenant-a" in message_sql
    assert "tenant-b" not in message_sql

    statement = lexical_search_statement(
        tenant_id="tenant-a",
        query="visa documents",
        source_types=("visa_guidance",),
        limit=5,
    )
    compiled = statement.compile()
    knowledge_sql = str(compiled)
    bound = " ".join(str(value) for value in compiled.params.values())
    assert "kb_chunks" in knowledge_sql
    assert "tenant-a" in bound
    assert "tenant-b" not in bound
    assert "tenant-b" not in knowledge_sql

    foreign = SimpleNamespace(
        tenant_id="tenant-b",
        content="other tenant policy",
        source_type="visa_guidance",
        document_id=str(uuid4()),
        chunk_id=str(uuid4()),
        title="Secret",
        score=1,
    )
    rows = MagicMock()
    rows.all.return_value = [foreign]
    session.execute = AsyncMock(return_value=rows)
    passages = await SqlKnowledgeClient(session).search(
        tenant_id="tenant-a",
        query="visa documents",
    )
    assert passages == []

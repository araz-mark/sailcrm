"""Search ``kb_chunks`` for one tenant. The query always filters ``tenant_id``."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.services.chatbot.src.core.rag.models import Passage
from backend.services.chatbot.src.domain.knowledge import KbChunk, KbDocument


def lexical_search_statement(
    *,
    tenant_id: str,
    query: str,
    source_types: tuple[str, ...] | None,
    limit: int,
) -> Select[Any]:
    """Rank chunks by simple full text. Both tables are limited to ``tenant_id``."""
    ts_query = func.plainto_tsquery("simple", query)
    document_text = func.to_tsvector("simple", KbChunk.content)
    rank = func.ts_rank(document_text, ts_query)
    filters: list[Any] = [
        KbChunk.tenant_id == tenant_id,
        KbDocument.tenant_id == tenant_id,
        document_text.bool_op("@@")(ts_query),
    ]
    if source_types:
        filters.append(KbDocument.source_type.in_(list(source_types)))
    return (
        select(
            KbChunk.id.label("chunk_id"),
            KbChunk.content,
            KbChunk.tenant_id,
            KbDocument.id.label("document_id"),
            KbDocument.title,
            KbDocument.source_type,
            rank.label("score"),
        )
        .join(
            KbDocument,
            (KbDocument.id == KbChunk.document_id)
            & (KbDocument.tenant_id == KbChunk.tenant_id),
        )
        .where(*filters)
        .order_by(rank.desc())
        .limit(limit)
    )


class SqlKnowledgeClient:
    """Read knowledge chunks through the chatbot database session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def search(
        self,
        *,
        tenant_id: str,
        query: str,
        source_types: tuple[str, ...] | None = None,
        limit: int = 5,
    ) -> list[Passage]:
        """Return matching chunks for this tenant. Other tenants are not queried."""
        text = query.strip()
        if not text:
            return []
        statement = lexical_search_statement(
            tenant_id=tenant_id,
            query=text,
            source_types=source_types,
            limit=limit,
        )
        result = await self._session.execute(statement)
        passages: list[Passage] = []
        for row in result.all():
            if row.tenant_id != tenant_id:
                continue
            passages.append(
                Passage(
                    tenant_id=row.tenant_id,
                    content=str(row.content),
                    source_type=str(row.source_type),
                    document_id=str(row.document_id),
                    chunk_id=str(row.chunk_id),
                    title=row.title,
                    score=float(row.score or 0),
                )
            )
        return passages

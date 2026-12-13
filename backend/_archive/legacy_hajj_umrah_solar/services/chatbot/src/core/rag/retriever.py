"""Load knowledge chunks and drop any row that is not this tenant's."""

from __future__ import annotations

from typing import Protocol

from backend.services.chatbot.src.core.rag.models import Passage


class KnowledgeStore(Protocol):
    """Tenant-filtered chunk search. Implementations must filter by ``tenant_id``."""

    async def search(
        self,
        *,
        tenant_id: str,
        query: str,
        source_types: tuple[str, ...] | None = None,
        limit: int = 5,
    ) -> list[Passage]:
        """Return chunks for this tenant only."""


class Retriever:
    """Call the store, then discard any passage whose tenant does not match."""

    def __init__(self, store: KnowledgeStore) -> None:
        self._store = store

    async def retrieve(
        self,
        *,
        tenant_id: str,
        query: str,
        source_types: tuple[str, ...],
        limit: int,
    ) -> list[Passage]:
        """Return this tenant's passages. A mismatched tenant id is dropped."""
        hits = await self._store.search(
            tenant_id=tenant_id,
            query=query,
            source_types=source_types,
            limit=limit,
        )
        return [hit for hit in hits if hit.tenant_id == tenant_id]

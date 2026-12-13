"""PostgreSQL pgvector store for tenant-scoped knowledge document chunks."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from backend.libs.db.connection import get_db_connection
from backend.libs.db.repositories.async_bridge import run_async_task
from backend.libs.db.repositories.row_primitives import (
    coerce_row,
    require_tenant_id,
    str_to_uuid,
    uuid_to_str,
)
from domain.knowledge_engine.knowledge_document import KnowledgeDocumentType

_DEFAULT_RESULT_LIMIT = 20
_PG_DOCUMENT_TYPE_TO_DOMAIN: dict[str, KnowledgeDocumentType] = {
    "FAQ": KnowledgeDocumentType.FAQ,
    "COUNTRY_GUIDE": KnowledgeDocumentType.COUNTRY_INFORMATION,
    "UNIVERSITY_GUIDE": KnowledgeDocumentType.UNIVERSITY_INFORMATION,
    "PROGRAM_GUIDE": KnowledgeDocumentType.PROGRAM_INFORMATION,
    "VISA_GUIDE": KnowledgeDocumentType.VISA_PROCESS,
    "SPECIAL_INSTRUCTIONS": KnowledgeDocumentType.CONSULTANT_INSTRUCTION,
    "TRAINING_MANUAL": KnowledgeDocumentType.GENERAL_KNOWLEDGE,
    "INTERNAL_POLICY": KnowledgeDocumentType.GENERAL_KNOWLEDGE,
}


class Module6VectorKnowledgeStore:
    """
    Tenant-scoped semantic search over ``knowledge_document_chunks``.

    Filters by ``tenant_id`` and optional governed ``document_ids`` using the
    canonical parent ``document_id`` column. Does not query governance tables.
    """

    supports_document_id_filter = True

    def search(
        self,
        *,
        embedding: Sequence[float],
        filters: Mapping[str, Any],
    ) -> tuple[dict[str, Any], ...]:
        """Search chunk embeddings scoped by tenant and optional document membership."""
        tenant_id = require_tenant_id(filters["tenant_id"])
        document_ids = filters.get("document_ids")
        if document_ids is not None and len(document_ids) == 0:
            return ()

        return run_async_task(
            self._search_async(
                tenant_id=tenant_id,
                embedding=list(embedding),
                filters=filters,
            )
        )

    async def _search_async(
        self,
        *,
        tenant_id: str,
        embedding: list[float],
        filters: Mapping[str, Any],
    ) -> tuple[dict[str, Any], ...]:
        document_ids = filters.get("document_ids")
        document_types = _coerce_document_type_filters(filters.get("document_types"))
        limit = int(filters.get("limit") or _DEFAULT_RESULT_LIMIT)

        sql = [
            "SELECT",
            "    c.id AS chunk_id,",
            "    c.document_id,",
            "    c.tenant_id,",
            "    c.content,",
            "    d.title,",
            "    d.document_type,",
            "    1 - (c.embedding <=> %s::vector) AS relevance_score",
            "FROM knowledge_document_chunks c",
            "JOIN knowledge_documents d",
            "  ON d.tenant_id = c.tenant_id AND d.id = c.document_id",
            "WHERE c.tenant_id = %s",
            "  AND c.embedding IS NOT NULL",
        ]
        params: list[Any] = [embedding, tenant_id]

        if document_ids is not None:
            sql.append("  AND c.document_id = ANY(%s)")
            params.append(
                [str_to_uuid(str(item), field_name="document_id") for item in document_ids]
            )

        if document_types:
            sql.append("  AND d.document_type = ANY(%s)")
            params.append(document_types)

        sql.append("ORDER BY c.embedding <=> %s::vector")
        params.append(embedding)
        sql.append("LIMIT %s")
        params.append(limit)

        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute("\n".join(sql), tuple(params))
                rows = await cur.fetchall()

        return tuple(_map_vector_chunk_row(row) for row in rows)


def _coerce_document_type_filters(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = (value,)
    normalized: list[str] = []
    for item in items:
        if hasattr(item, "value"):
            normalized.append(str(getattr(item, "value")))
        else:
            normalized.append(str(item))
    return normalized


def _map_vector_chunk_row(row: Mapping[str, Any] | Any) -> dict[str, Any]:
    data = coerce_row(row)
    document_type = data.get("document_type")
    domain_type = _PG_DOCUMENT_TYPE_TO_DOMAIN.get(
        str(document_type),
        KnowledgeDocumentType.GENERAL_KNOWLEDGE,
    )
    chunk_id = uuid_to_str(data["chunk_id"], field_name="chunk_id")
    document_id = uuid_to_str(data["document_id"], field_name="document_id")
    return {
        "chunk_id": chunk_id,
        "document_id": document_id,
        "tenant_id": require_tenant_id(data["tenant_id"]),
        "title": str(data["title"]),
        "content": str(data["content"]),
        "document_type": domain_type.value,
        "relevance_score": float(data["relevance_score"]),
    }


__all__ = ["Module6VectorKnowledgeStore"]

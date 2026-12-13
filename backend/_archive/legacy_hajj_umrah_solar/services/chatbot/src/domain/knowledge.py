"""Tenant knowledge documents. Live prices are not stored here."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from backend.libs.contracts.models.base import Base
from backend.libs.contracts.models.mixins import (
    TenantScopedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)
from backend.services.chatbot.src.domain.enums import KnowledgeSourceType

EMBEDDING_DIM = 768


class Vector(UserDefinedType):
    """pgvector column. The Python package is not required to map it."""

    cache_ok = True

    def __init__(self, dimensions: int = EMBEDDING_DIM) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **kw: Any) -> str:
        """Return the PostgreSQL type name."""
        del kw
        return f"vector({self.dimensions})"


def _source_types() -> str:
    return ", ".join(f"'{item.value}'" for item in KnowledgeSourceType)


class KbDocument(Base, UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin):
    """One source document for a tenant. ``source_type`` is a knowledge kind."""

    __tablename__ = "kb_documents"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "source_type",
            "source_key",
            name="uq_kb_documents_tenant_source",
        ),
        CheckConstraint(
            f"source_type IN ({_source_types()})",
            name="ck_kb_documents_source_type",
        ),
    )

    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_key: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    document_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )


class KbChunk(Base, UUIDPrimaryKeyMixin, TenantScopedMixin):
    """One searchable slice of a knowledge document."""

    __tablename__ = "kb_chunks"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "document_id",
            "chunk_index",
            name="uq_kb_chunks_tenant_doc_index",
        ),
    )

    document_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("kb_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    embedding_model: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    embedded_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    embedding: Mapped[Optional[str]] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

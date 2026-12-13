"""Client document domain entities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID


@dataclass
class ClientDocumentRecord:
    """Persisted client document metadata (bytes live in Supabase Storage)."""

    id: UUID
    tenant_id: str
    lead_id: UUID
    title: Optional[str]
    filename: str
    storage_key: str
    mime_type: str
    size_bytes: int
    document_type: str
    uploaded_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime

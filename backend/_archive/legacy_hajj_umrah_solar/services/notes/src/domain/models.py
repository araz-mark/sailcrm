"""Contact note domain entities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID


@dataclass(frozen=True)
class ContactNoteRecord:
    """A persisted internal note written against a tenant contact.

    ``created_by_name`` is resolved from ``users`` on read rather than stored, so
    renaming a team member also renames the author line on their older notes.
    """

    id: UUID
    tenant_id: str
    contact_id: UUID
    body: str
    color: str
    pinned: bool
    created_at: datetime
    updated_at: datetime
    title: Optional[str] = None
    created_by: Optional[UUID] = None
    created_by_name: Optional[str] = None
    updated_by: Optional[UUID] = None

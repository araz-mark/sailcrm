"""Branch domain types."""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID


@dataclass(frozen=True)
class BranchRecord:
    """Branch entity."""

    id: UUID
    tenant_id: str
    name: str
    city: Optional[str]
    address: Optional[str]
    status: str
    created_at: datetime
    updated_at: datetime

"""Domain entities for the tenant company profile and its lead vocabularies."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID


@dataclass(frozen=True)
class CompanyProfile:
    """Legal and contact identity a tenant prints on its own documents."""

    id: UUID
    tenant_id: str
    name: str
    legal_name: Optional[str]
    email: str
    phone: str
    website: Optional[str]
    address: Optional[str]
    currency: str
    logo_url: Optional[str]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class LogoUploadFile:
    """Company logo uploaded by a tenant admin, already read off the request."""

    filename: str
    content_type: Optional[str]
    content: bytes


@dataclass(frozen=True)
class LeadSource:
    """One way this tenant's leads arrive (website form, referral, ad campaign)."""

    id: UUID
    name: str
    is_active: bool


@dataclass(frozen=True)
class LeadSourcePatch:
    """Fields a caller may change on a stored lead source."""

    name: Optional[str] = None
    is_active: Optional[bool] = None


@dataclass(frozen=True)
class LeadPipelineStage:
    """One stage of the tenant's own lead pipeline, ordered by ``position``."""

    id: UUID
    name: str
    position: int
    is_active: bool
    is_sale_stage: bool = False


@dataclass(frozen=True)
class LeadPipelineStagePatch:
    """Fields a caller may change on a stored pipeline stage."""

    name: Optional[str] = None
    position: Optional[int] = None
    is_active: Optional[bool] = None
    is_sale_stage: Optional[bool] = None

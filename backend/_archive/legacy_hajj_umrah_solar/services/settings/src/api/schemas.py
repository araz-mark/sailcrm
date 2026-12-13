"""Pydantic I/O models for the tenant settings API.

Covers the company profile, its display currency, and the lead vocabularies
(sources and pipeline stages) the tenant edits from the same screen.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

_CURRENCY_CODE_RE = re.compile(r"^[A-Za-z]{3}$")

# Matches the varchar length of ``lead_sources.name`` / ``lead_pipeline_stages.name``.
_OPTION_NAME_MAX_LENGTH = 120


class CompanyProfileUpdateRequest(BaseModel):
    """Company identity saved from the Company profile tab."""

    name: str = Field(..., max_length=255, description="Company display name")
    legal_name: Optional[str] = Field(
        None,
        max_length=255,
        description="Registered legal name printed on invoices",
    )
    email: EmailStr = Field(..., description="Contact email shown to customers")
    phone: str = Field(..., max_length=50, description="Contact phone number")
    website: Optional[str] = Field(None, max_length=2048, description="Company website")
    address: Optional[str] = Field(None, max_length=512, description="Registered address")
    currency: str = Field(
        ...,
        min_length=3,
        max_length=3,
        description="Default currency for pricing and invoices (ISO 4217)",
    )

    @field_validator("name", "phone")
    @classmethod
    def require_non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("value cannot be empty")
        return stripped

    @field_validator("legal_name", "website", "address")
    @classmethod
    def strip_optional_fields(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        code = value.strip().upper()
        if not _CURRENCY_CODE_RE.match(code):
            raise ValueError("currency must be a 3-letter ISO code")
        return code

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "AeroSolar",
                "legal_name": "AeroSolar Technologies (Pvt) Ltd",
                "email": "hello@aerosolar.example",
                "phone": "+92 21 3456 7890",
                "website": "https://aerosolar.example",
                "address": "Office 402, Clifton Block 5, Karachi, Pakistan",
                "currency": "USD",
            }
        }
    )


class CompanyProfileResponse(BaseModel):
    """Company profile for the authenticated tenant."""

    id: Optional[UUID] = Field(None, description="Row id once the profile has been saved")
    tenant_id: str = Field(..., description="Tenant identifier")
    name: str = Field(..., description="Company display name")
    legal_name: Optional[str] = Field(None, description="Registered legal name")
    email: str = Field(..., description="Contact email")
    phone: str = Field(..., description="Contact phone number")
    website: Optional[str] = Field(None, description="Company website")
    address: Optional[str] = Field(None, description="Registered address")
    currency: str = Field(..., description="Default currency (ISO 4217)")
    logo_url: Optional[str] = Field(
        None,
        description="Browser-ready logo URL (signed when the logo lives in storage)",
    )
    created_at: Optional[datetime] = Field(None, description="Created timestamp")
    updated_at: Optional[datetime] = Field(None, description="Last update timestamp")

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "550e8400-e29b-41d4-a716-446655440000",
                "tenant_id": "acme",
                "name": "AeroSolar",
                "legal_name": "AeroSolar Technologies (Pvt) Ltd",
                "email": "hello@aerosolar.example",
                "phone": "+92 21 3456 7890",
                "website": "https://aerosolar.example",
                "address": "Office 402, Clifton Block 5, Karachi, Pakistan",
                "currency": "USD",
                "logo_url": "https://cdn.example.com/logo.png",
                "created_at": "2026-11-06T12:00:00Z",
                "updated_at": "2026-11-06T12:30:00Z",
            }
        },
    )


class TenantCurrencyResponse(BaseModel):
    """Display currency of the tenant, for screens that only format prices."""

    currency: str = Field(..., description="Default currency (ISO 4217)")

    model_config = ConfigDict(json_schema_extra={"example": {"currency": "PKR"}})


class CompanyLogoUploadResponse(BaseModel):
    """Result of uploading a company logo."""

    message: str = Field(default="Logo uploaded successfully")
    logo_url: str = Field(..., description="Browser-ready logo URL (signed when applicable)")
    company: CompanyProfileResponse = Field(..., description="Profile with the new logo")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "message": "Logo uploaded successfully",
                "logo_url": "https://cdn.example.com/logo.png",
                "company": {
                    "tenant_id": "acme",
                    "name": "AeroSolar",
                    "email": "hello@aerosolar.example",
                    "phone": "+92 21 3456 7890",
                    "currency": "USD",
                },
            }
        }
    )


class LeadSourceCreate(BaseModel):
    """A new lead source option for the tenant."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=_OPTION_NAME_MAX_LENGTH,
        description="Where the lead came from, unique per tenant",
    )

    @field_validator("name")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={"example": {"name": "Website form"}},
    )


class LeadSourceUpdate(BaseModel):
    """Rename a lead source, or hide it from the lead dropdowns."""

    name: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=_OPTION_NAME_MAX_LENGTH,
    )
    is_active: Optional[bool] = Field(
        default=None,
        description="``false`` keeps the option for stored leads but hides it when creating one",
    )

    @field_validator("name")
    @classmethod
    def _reject_blank(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not value.strip():
            raise ValueError("must not be blank")
        return value

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={"example": {"name": "Website form", "is_active": True}},
    )


class LeadSourceResponse(BaseModel):
    """One stored lead source option."""

    id: UUID
    name: str
    is_active: bool

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "0f2c7d1e-5b34-4f2a-9c8d-1a2b3c4d5e6f",
                "name": "Website form",
                "is_active": True,
            }
        }
    )


class LeadPipelineStageCreate(BaseModel):
    """A new stage appended to the end of the tenant's lead pipeline."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=_OPTION_NAME_MAX_LENGTH,
        description="Stage name, unique per tenant",
    )
    is_sale_stage: bool = Field(
        default=False,
        description=(
            "Marks the stage as an outcome: a lead moved into it is stamped as a sale "
            "for sales analytics"
        ),
    )

    @field_validator("name")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={"example": {"name": "Sale", "is_sale_stage": True}},
    )


class LeadPipelineStageUpdate(BaseModel):
    """Rename a stage, hide it, flag it as a sale stage, or move it."""

    name: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=_OPTION_NAME_MAX_LENGTH,
    )
    is_active: Optional[bool] = Field(
        default=None,
        description="``false`` keeps the stage for stored leads but hides it when moving one",
    )
    is_sale_stage: Optional[bool] = Field(
        default=None,
        description="``true`` marks the stage as an outcome that counts as a sale",
    )
    position: Optional[int] = Field(
        default=None,
        ge=0,
        description="0-based position in the pipeline",
    )

    @field_validator("name")
    @classmethod
    def _reject_blank(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not value.strip():
            raise ValueError("must not be blank")
        return value

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={"example": {"name": "Sale", "is_sale_stage": True}},
    )


class LeadPipelineStageResponse(BaseModel):
    """One stored pipeline stage."""

    id: UUID
    name: str
    position: int
    is_active: bool
    is_sale_stage: bool = Field(
        default=False,
        description="True when entering this stage marks the lead as a sale",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "6d5c4b3a-2f1e-4d3c-8b7a-9f0e1d2c3b4a",
                "name": "Sale",
                "position": 4,
                "is_active": True,
                "is_sale_stage": True,
            }
        }
    )


class LeadPipelineStageOrderRequest(BaseModel):
    """Every stage id of the tenant, in the order the pipeline should run."""

    stage_ids: list[UUID] = Field(
        ...,
        min_length=1,
        description="Stage ids in their new order; the list is renumbered 0..n-1",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "stage_ids": [
                    "6d5c4b3a-2f1e-4d3c-8b7a-9f0e1d2c3b4a",
                    "0f2c7d1e-5b34-4f2a-9c8d-1a2b3c4d5e6f",
                ]
            }
        }
    )

"""Request/response types for the tenant's manufacturer list.

The five product forms share one picker per catalogue tab, so the brand list is
one collection filtered by ``category`` instead of five endpoints. Writes are
tenant-admin actions; reads are open to any signed-in role because the forms
render the options for whoever is entering a product.
"""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.services.products.src.domain.constants import ProductCategory


class ProductBrandCreate(BaseModel):
    """A new manufacturer/brand name for one catalogue tab."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={"example": {"category": "panels", "name": "Jinko Solar"}},
    )

    category: ProductCategory = Field(..., description="Catalogue tab the name belongs to")
    name: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="Manufacturer/brand name, unique per tenant and tab",
    )

    @field_validator("name")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class ProductBrandUpdate(BaseModel):
    """Rename a brand, or hide it from the pickers without deleting it."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={"example": {"name": "Jinko Solar", "is_active": True}},
    )

    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    is_active: Optional[bool] = Field(
        default=None,
        description="``false`` keeps the name for old products but hides it in the form",
    )

    @field_validator("name")
    @classmethod
    def _reject_blank(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not value.strip():
            raise ValueError("must not be blank")
        return value


class ProductBrandResponse(BaseModel):
    """One stored brand name."""

    id: UUID
    category: ProductCategory
    name: str
    is_active: bool

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "b5a1f0f8-3d0c-4c5b-9d2e-6f7a8b9c0d1e",
                "category": "panels",
                "name": "Jinko Solar",
                "is_active": True,
            }
        }
    )

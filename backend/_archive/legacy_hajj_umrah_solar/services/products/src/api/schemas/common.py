"""Schemas shared by every catalogue category.

``ProductBase`` holds the columns every category writes; the five category
modules inherit it instead of duplicating field definitions.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.services.products.src.domain.constants import ProductStatus


class ProductBase(BaseModel):
    """The columns every catalogue tab shares."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(..., min_length=1, max_length=80, description="Display name of the product")
    sku: str = Field(
        ...,
        min_length=1,
        max_length=40,
        description="Model number for hardware tabs, internal SKU otherwise",
    )
    brand: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="Manufacturer, or the provider for services",
    )
    spec: Optional[str] = Field(
        None,
        max_length=300,
        description="One-line summary; derived from the category fields when omitted",
    )
    unit_price: float = Field(..., ge=0, description="Selling price per unit")
    buy_price: Optional[float] = Field(
        None,
        ge=0,
        description="Purchase price per unit (required by the hardware tabs)",
    )
    stock: int = Field(0, ge=0, description="Units in stock")
    status: ProductStatus = Field(ProductStatus.DRAFT, description="Catalogue status")

    @field_validator("name", "sku", "brand", "spec")
    @classmethod
    def _reject_blank(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not value.strip():
            raise ValueError("must not be blank")
        return value

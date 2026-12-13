"""Request/response types for the tenant shop (ecommerce) catalogue.

The shape mirrors ``frontend/src/features/ecommerce/types.ts``: a product owns
option axes and one variant per combination, and the price, SKU, offer and
stock all sit on the variant. ``product_type`` is free text with no enum — a
shop sells whatever it sells — unlike ``channel``/``status``/``weight_unit``,
whose values the database constrains.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.services.products.src.domain.constants import (
    DEFAULT_LOW_STOCK_THRESHOLD,
    MAX_ECOMMERCE_VARIANTS,
    MAX_GALLERY_IMAGES,
    MAX_PRODUCT_OPTIONS,
    EcommerceChannel,
    EcommerceStatus,
    InventoryPolicy,
    WeightUnit,
)


class EcommerceOptionSchema(BaseModel):
    """One option axis of the variant matrix."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(..., min_length=1, max_length=40, description="e.g. Size")
    values: list[str] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="One entry per variant value, e.g. S, M, L",
    )

    @field_validator("values")
    @classmethod
    def _strip_values(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values]


class EcommerceVariantPayload(BaseModel):
    """A variant as the create/edit drawer submits it."""

    model_config = ConfigDict(str_strip_whitespace=True)

    id: Optional[UUID] = Field(
        None,
        description="Echoed back for an existing row; omitted for a new one",
    )
    option_values: list[str] = Field(
        default_factory=list,
        max_length=MAX_PRODUCT_OPTIONS,
        description="Ordered like the product's options; empty for a default variant",
    )
    sku: str = Field(..., min_length=1, max_length=64, description="Unique per tenant")
    barcode: Optional[str] = Field(None, max_length=64, description="Shopify's barcode / GTIN")
    buy_price: Optional[float] = Field(None, ge=0, description="Cost per item")
    unit_price: float = Field(..., ge=0, description="Selling price (Shopify 'Price')")
    compare_at_price: Optional[float] = Field(
        None,
        ge=0,
        description="Struck-through was price; must be higher than unit_price",
    )
    inventory_quantity: int = Field(0, ge=0, description="Units available to sell")
    inventory_policy: InventoryPolicy = Field(
        InventoryPolicy.DENY,
        description="deny stops selling at zero; continue takes backorders",
    )
    weight: Optional[float] = Field(None, ge=0, description="Weight in the product's unit")

    @field_validator("option_values")
    @classmethod
    def _strip_option_values(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values]


class EcommerceVariantResponse(EcommerceVariantPayload):
    """A stored variant; every row the API returns has an id."""

    id: UUID = Field(..., description="Variant id")


class EcommerceProductPayload(BaseModel):
    """The create and update body (the shop form submits the same shape)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(..., min_length=1, max_length=140)
    handle: Optional[str] = Field(
        None,
        max_length=160,
        description="Storefront slug; derived from the title when omitted",
    )
    description: Optional[str] = Field(None, max_length=5000)
    vendor: Optional[str] = Field(None, max_length=120)
    product_type: Optional[str] = Field(
        None,
        max_length=80,
        description="Free-text category; a shop can sell anything",
    )
    collection: Optional[str] = Field(None, max_length=120)
    tags: list[str] = Field(default_factory=list, max_length=40)
    channel: EcommerceChannel = EcommerceChannel.SHOPIFY
    status: EcommerceStatus = EcommerceStatus.DRAFT
    options: list[EcommerceOptionSchema] = Field(
        default_factory=list,
        max_length=MAX_PRODUCT_OPTIONS,
    )
    variants: list[EcommerceVariantPayload] = Field(
        ...,
        min_length=1,
        max_length=MAX_ECOMMERCE_VARIANTS,
    )
    images: list[str] = Field(default_factory=list, max_length=MAX_GALLERY_IMAGES)
    track_inventory: bool = True
    low_stock_threshold: int = Field(DEFAULT_LOW_STOCK_THRESHOLD, ge=0, le=1_000_000)
    requires_shipping: bool = True
    weight_unit: WeightUnit = WeightUnit.KG

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, tags: list[str]) -> list[str]:
        cleaned: list[str] = []
        for tag in tags:
            value = tag.strip()
            if value and value.lower() not in {seen.lower() for seen in cleaned}:
                cleaned.append(value)
        return cleaned

    @field_validator("images")
    @classmethod
    def _check_images(cls, images: list[str]) -> list[str]:
        for image in images:
            if len(image) > 2048:
                raise ValueError("an image reference is longer than 2048 characters")
        return images


class EcommerceProductResponse(BaseModel):
    """One shop product as the table and the edit drawer read it."""

    id: UUID
    title: str
    handle: str
    description: Optional[str] = None
    vendor: Optional[str] = None
    product_type: Optional[str] = None
    collection: Optional[str] = None
    tags: list[str]
    channel: EcommerceChannel
    status: EcommerceStatus
    options: list[EcommerceOptionSchema]
    variants: list[EcommerceVariantResponse]
    images: list[str] = Field(..., description="Signed URLs; the first is the cover")
    track_inventory: bool
    low_stock_threshold: int
    requires_shipping: bool
    weight_unit: WeightUnit
    updated_at: datetime


class EcommerceProductPageResponse(BaseModel):
    """One page of shop products, matching the frontend ``Paginated`` shape."""

    items: list[EcommerceProductResponse]
    total: int = Field(..., ge=0)
    page: int = Field(..., ge=1)
    page_size: int = Field(..., ge=1)

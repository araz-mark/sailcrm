"""Package schemas.

A package is a bundle of other catalogue rows, so it has no detail table: the
form's free-text "Includes" line is stored on ``products.spec`` and the one
image it captures becomes the cover row of ``product_images``.

``spec`` is redeclared as required here — the shared base leaves it optional
because every other tab derives it — because ``ck_products_spec_not_blank``
would reject a package without one.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.services.products.src.api.schemas.common import ProductBase
from backend.services.products.src.domain.constants import ProductStatus


class PackageDetails(BaseModel):
    """The optional block: the form's single image."""

    model_config = ConfigDict(str_strip_whitespace=True)

    image_url: Optional[str] = Field(
        None,
        max_length=2048,
        description=(
            "Cover image from POST /api/v1/products/images; stored as position 0 "
            "of product_images and returned as a browser-ready URL"
        ),
    )


class PackageCreate(ProductBase):
    """Request body for ``POST /api/v1/products`` on the packages tab."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "category": "packages",
                "name": "Home 5 kW bundle",
                "sku": "PKG-HOME5",
                "brand": "AeroSolar",
                "spec": "12 panels · 5 kW inverter · battery",
                "unit_price": 5400,
                "stock": 9,
                "status": "active",
            }
        },
    )

    category: Literal["packages"] = Field("packages", description="Catalogue discriminator")
    spec: str = Field(
        ...,
        min_length=1,
        max_length=300,
        description="The form's 'Includes' line; stays as typed instead of being derived",
    )
    package: Optional[PackageDetails] = Field(
        None,
        description="Optional block holding the cover image",
    )


class PackageUpdate(PackageCreate):
    """Request body for ``PUT /api/v1/products/{id}``; the category cannot change."""


class PackageResponse(BaseModel):
    """One package row as the catalogue table and edit drawer consume it."""

    id: UUID = Field(..., description="Product UUID")
    category: Literal["packages"] = Field("packages", description="Catalogue discriminator")
    name: str
    sku: str
    brand: str
    spec: str = Field(..., description="Stored includes line")
    unit_price: float
    buy_price: Optional[float] = None
    stock: int
    status: ProductStatus
    updated_at: datetime
    package: Optional[PackageDetails] = Field(
        None,
        description="Cover image; absent when the form never captured one",
    )

"""Panel (module) schemas.

``PanelCreate`` carries the required main-form fields exactly as
``PanelFormDrawer.tsx`` submits them: ``rated_power`` at the top level plus the
engineering block nested under ``panel``. Inside that block every field is
optional, because the whole "Additional info" section is, and ``buy_price`` is
required on the base body because ``ck_products_category_required_fields``
demands it for the panels tab.

``PanelResponse`` re-attaches the stored details so the edit drawer can show
what the create form captured.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.services.products.src.api.schemas.common import ProductBase
from backend.services.products.src.domain.constants import PanelType, ProductStatus


class PanelDetails(BaseModel):
    """Panel rating and the optional engineering block from "Additional info"."""

    model_config = ConfigDict(str_strip_whitespace=True)

    cell_technology: Optional[str] = Field(None, max_length=80, description="e.g. N-type TOPCon")
    panel_type: Optional[PanelType] = Field(None, description="Monofacial or bifacial")
    efficiency: Optional[float] = Field(
        None, ge=0, le=100, description="Module efficiency, percent"
    )
    dimensions: Optional[str] = Field(None, max_length=80, description="e.g. 2278 × 1134 × 35 mm")
    weight: Optional[float] = Field(None, ge=0, description="Weight, kg")
    manufacturing_country: Optional[str] = Field(None, max_length=80)
    voc: Optional[float] = Field(None, ge=0, description="Open-circuit voltage, volts")
    vmp: Optional[float] = Field(None, ge=0, description="Maximum-power voltage, volts")
    isc: Optional[float] = Field(None, ge=0, description="Short-circuit current, amps")
    imp: Optional[float] = Field(None, ge=0, description="Maximum-power current, amps")
    warranty: Optional[str] = Field(
        None,
        max_length=120,
        description="e.g. 12-year product / 30-year performance",
    )
    image_url: Optional[str] = Field(
        None,
        max_length=2048,
        description=(
            "Cover image from POST /api/v1/products/images; stored as position 0 "
            "of product_images and returned as a browser-ready URL"
        ),
    )
    datasheet_url: Optional[str] = Field(None, max_length=2048)
    description: Optional[str] = Field(None, max_length=2000)


class PanelCreate(ProductBase):
    """Request body for ``POST /api/v1/products`` on the panels tab."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "category": "panels",
                "name": "Jinko Tiger Neo 580",
                "sku": "JKO-TN-580",
                "brand": "Jinko",
                "unit_price": 145,
                "buy_price": 121,
                "stock": 240,
                "status": "active",
                "rated_power": 580,
                "panel": {
                    "cell_technology": "N-type TOPCon",
                    "panel_type": "bifacial",
                    "efficiency": 22.5,
                    "dimensions": "2278 × 1134 × 35 mm",
                    "weight": 32.5,
                    "manufacturing_country": "China",
                    "voc": 51.2,
                    "vmp": 43.1,
                    "isc": 14.2,
                    "imp": 13.5,
                    "warranty": "12-year product / 30-year performance",
                },
            }
        },
    )

    category: Literal["panels"] = Field("panels", description="Catalogue discriminator")
    rated_power: int = Field(..., ge=0, description="Rated power, W (required main-form field)")
    panel: Optional[PanelDetails] = Field(
        None,
        description="Electrical and physical details; omitted when the section is left empty",
    )
    buy_price: float = Field(..., ge=0, description="Purchase price; required for hardware tabs")


class PanelUpdate(PanelCreate):
    """Request body for ``PUT /api/v1/products/{id}``; the category cannot change."""


class PanelResponse(BaseModel):
    """One panel row as the catalogue table and edit drawer consume it."""

    id: UUID = Field(..., description="Product UUID")
    category: Literal["panels"] = Field("panels", description="Catalogue discriminator")
    name: str
    sku: str
    brand: str
    spec: str = Field(..., description="Stored one-line capacity summary")
    unit_price: float
    buy_price: Optional[float] = None
    stock: int
    status: ProductStatus
    updated_at: datetime
    rated_power: Optional[int] = Field(
        None,
        description="Rated power, W; the base row always stores it for a panel",
    )
    panel: Optional[PanelDetails] = Field(
        None,
        description="Electrical and physical details; absent when none were captured",
    )

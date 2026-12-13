"""Service (labour / scope) schemas.

``ServiceCreate`` carries the required main-form fields
(``service_category``, ``service_subcategory``, ``pricing_type``,
``description``). ``unit_price`` is required unless ``pricing_type`` is
``custom-quote``, which the validator enforces so the database CHECK
``ck_products_custom_quote_has_no_price`` is never hit at runtime.
``ServiceDetails`` covers the optional scope block.

The description travels inside the ``service`` block exactly as
``ServiceFormDrawer.tsx`` submits it, but it is stored on ``products`` because
``ck_products_category_required_fields`` demands a non-blank description for the
services tab. ``buy_price`` is the one column the hardware tabs require and this
one does not, so it stays optional here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.services.products.src.api.schemas.common import ProductBase
from backend.services.products.src.domain.constants import (
    SERVICE_SUBCATEGORY_BY_CATEGORY,
    CustomerType,
    DurationUnit,
    ProductStatus,
    ServiceCategory,
    ServicePricingType,
    ServiceSubcategory,
    SystemType,
    WarrantyUnit,
)


class ServiceDetails(BaseModel):
    """The scope block: the required description plus everything optional."""

    model_config = ConfigDict(str_strip_whitespace=True)

    description: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description=(
            "Required main-form field; stored on products.description because "
            "ck_products_category_required_fields demands it for a service"
        ),
    )
    customer_types: Optional[list[CustomerType]] = Field(
        None,
        description="Who the service is sold to",
    )
    system_types: Optional[list[SystemType]] = Field(
        None,
        description="System types the crew works on",
    )
    min_system_capacity: Optional[float] = Field(
        None,
        ge=0,
        description="Smallest system the service covers, kW",
    )
    max_system_capacity: Optional[float] = Field(
        None,
        ge=0,
        description="Largest system the service covers, kW",
    )
    service_areas: Optional[list[str]] = Field(
        None,
        description="Cities the crew covers; free text so a new city needs no migration",
    )
    estimated_duration: Optional[float] = Field(
        None,
        ge=0,
        description="How long the job takes, paired with duration_unit",
    )
    duration_unit: Optional[DurationUnit] = Field(None, description="Hours or days")
    warranty: Optional[float] = Field(
        None,
        ge=0,
        description="Workmanship warranty, paired with warranty_unit",
    )
    warranty_unit: Optional[WarrantyUnit] = Field(None, description="Months or years")
    images: Optional[list[str]] = Field(
        None,
        description="Gallery payload; the first entry is stored as the cover image",
    )
    additional_terms: Optional[str] = Field(None, max_length=2000)

    @field_validator("service_areas")
    @classmethod
    def _reject_blank_areas(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        """A blank city would sit in the picker as an unlabelled option."""
        if value is None:
            return None

        areas = [area.strip() for area in value]
        if any(not area for area in areas):
            raise ValueError("service areas must not be blank")
        return areas

    @model_validator(mode="after")
    def _validate_ranges(self) -> "ServiceDetails":
        """Mirror the CHECK constraint on ``product_service_specs``."""
        if (
            self.min_system_capacity is not None
            and self.max_system_capacity is not None
            and self.min_system_capacity > self.max_system_capacity
        ):
            raise ValueError("min_system_capacity must not exceed max_system_capacity")

        return self


class ServiceCreate(ProductBase):
    """Request body for ``POST /api/v1/products`` on the services tab."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "category": "services",
                "name": "Rooftop installation",
                "sku": "SRV-LX9K2P",
                "brand": "AeroSolar crew",
                "unit_price": 420,
                "stock": 0,
                "status": "active",
                "service_category": "installation",
                "service_subcategory": "residential",
                "pricing_type": "per-kw",
                "service": {
                    "description": "Rooftop install including wiring and commissioning.",
                    "customer_types": ["residential"],
                    "system_types": ["on-grid", "hybrid"],
                    "min_system_capacity": 3,
                    "max_system_capacity": 25,
                    "service_areas": ["Lahore", "Islamabad"],
                    "estimated_duration": 2,
                    "duration_unit": "days",
                    "warranty": 12,
                    "warranty_unit": "months",
                },
            }
        },
    )

    category: Literal["services"] = Field("services", description="Catalogue discriminator")
    service_category: ServiceCategory = Field(
        ...,
        description="Required main-form field: the headline group the service is filed under",
    )
    service_subcategory: ServiceSubcategory = Field(
        ...,
        description="Required main-form field: one of the options the chosen category offers",
    )
    pricing_type: ServicePricingType = Field(
        ...,
        description="Required main-form field: how the service is billed",
    )
    service: ServiceDetails = Field(
        ...,
        description="Description plus the optional scope block",
    )

    @model_validator(mode="after")
    def _validate_service(self) -> "ServiceCreate":
        """Keep the pairings the form enforces and the table cannot check."""
        allowed = SERVICE_SUBCATEGORY_BY_CATEGORY[self.service_category.value]
        if self.service_subcategory.value not in allowed:
            raise ValueError(
                f"service_subcategory for {self.service_category.value} must be one of: "
                f"{', '.join(allowed)}"
            )

        if self.pricing_type is ServicePricingType.CUSTOM_QUOTE and self.unit_price != 0:
            raise ValueError("a custom-quote service carries no unit price")

        return self


class ServiceUpdate(ServiceCreate):
    """Request body for ``PUT /api/v1/products/{id}``; the category cannot change."""


class ServiceResponse(BaseModel):
    """One service row as the catalogue table and edit drawer consume it."""

    id: UUID = Field(..., description="Product UUID")
    category: Literal["services"] = Field("services", description="Catalogue discriminator")
    name: str
    sku: str
    brand: str
    spec: str = Field(..., description="Stored one-line scope summary")
    unit_price: float
    buy_price: Optional[float] = None
    stock: int
    status: ProductStatus
    updated_at: datetime
    service_category: Optional[ServiceCategory] = Field(
        None,
        description="Headline group; the base row always stores it for a service",
    )
    service_subcategory: Optional[ServiceSubcategory] = None
    pricing_type: Optional[ServicePricingType] = None
    service: Optional[ServiceDetails] = Field(
        None,
        description="Description plus the optional scope block; absent when nothing was captured",
    )

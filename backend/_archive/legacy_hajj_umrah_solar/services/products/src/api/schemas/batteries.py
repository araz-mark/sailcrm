"""Battery schemas.

``BatteryCreate`` carries the required main-form fields
(``chemistry``, ``nominal_capacity``, ``nominal_voltage``, ``buy_price``) inside
the ``battery`` block exactly as ``BatteryFormDrawer.tsx`` submits them, while
the storage spec block and the gallery stay optional because the whole
"Additional info" section is.

``ck_products_category_required_fields`` demands those three values on the base
row, so they are required here too; everything else is nullable and may be
omitted. ``BatteryResponse`` re-attaches the stored details so the edit drawer
can show what the create form captured.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.services.products.src.api.schemas.common import ProductBase
from backend.services.products.src.domain.constants import (
    BatteryChemistry,
    BatteryType,
    CommunicationProtocol,
    ProductStatus,
)


class BatteryDetails(BaseModel):
    """Storage rating and the optional engineering block from "Additional info"."""

    model_config = ConfigDict(str_strip_whitespace=True)

    chemistry: BatteryChemistry = Field(..., description="Required main-form field: cell chemistry")
    nominal_capacity: float = Field(..., ge=0, description="Required main-form field, kWh")
    nominal_voltage: float = Field(..., ge=0, description="Required main-form field, volts")
    usable_capacity: Optional[float] = Field(None, ge=0, description="Usable capacity, kWh")
    depth_of_discharge: Optional[float] = Field(
        None, ge=0, le=100, description="Depth of discharge, percent"
    )
    max_charging_current: Optional[float] = Field(None, ge=0, description="Maximum current, amps")
    max_discharging_current: Optional[float] = Field(
        None, ge=0, description="Maximum discharge current, amps"
    )
    max_charging_power: Optional[float] = Field(None, ge=0, description="Maximum charge power, kW")
    max_discharging_power: Optional[float] = Field(
        None, ge=0, description="Maximum discharge power, kW"
    )
    cycle_life: Optional[int] = Field(None, ge=0, description="Rated charge/discharge cycles")
    round_trip_efficiency: Optional[float] = Field(
        None, ge=0, le=100, description="Round-trip efficiency, percent"
    )
    battery_type: Optional[BatteryType] = Field(None, description="Mounting style")
    expandable: Optional[bool] = Field(None, description="Whether extra units can be stacked on")
    max_expandable_units: Optional[int] = Field(
        None, ge=0, description="Extra units allowed on top of the master pack"
    )
    warranty_years: Optional[int] = Field(None, ge=0, description="Warranty length, years")
    operating_temperature_min: Optional[float] = Field(
        None, description="Minimum operating temperature, degrees Celsius"
    )
    operating_temperature_max: Optional[float] = Field(
        None, description="Maximum operating temperature, degrees Celsius"
    )
    compatible_inverter_models: Optional[list[str]] = Field(
        None,
        description="Model numbers picked from the inverters tab",
    )
    communication_protocols: Optional[list[CommunicationProtocol]] = Field(
        None,
        description="BMS protocols the pack speaks",
    )
    manufacturing_country: Optional[str] = Field(None, max_length=80)
    images: Optional[list[str]] = Field(
        None,
        description="Gallery payload; the first entry is stored as the cover image",
    )
    datasheet_url: Optional[str] = Field(None, max_length=2048)
    description: Optional[str] = Field(None, max_length=2000)

    @field_validator("compatible_inverter_models")
    @classmethod
    def _reject_blank_models(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        """Drop nothing: a blank model number would silently widen compatibility."""
        if value is None:
            return None

        models = [model.strip() for model in value]
        if any(not model for model in models):
            raise ValueError("model numbers must not be blank")
        return models

    @model_validator(mode="after")
    def _validate_ranges(self) -> "BatteryDetails":
        """Mirror the CHECK constraint on ``product_battery_specs``."""
        if (
            self.operating_temperature_min is not None
            and self.operating_temperature_max is not None
            and self.operating_temperature_min > self.operating_temperature_max
        ):
            raise ValueError(
                "operating_temperature_min must not exceed operating_temperature_max"
            )

        return self


class BatteryCreate(ProductBase):
    """Request body for ``POST /api/v1/products`` on the batteries tab."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "category": "batteries",
                "name": "US5000 48 V",
                "sku": "PYL-US5000",
                "brand": "Pylontech",
                "unit_price": 1290,
                "buy_price": 1120,
                "stock": 30,
                "status": "active",
                "battery": {
                    "chemistry": "lfp",
                    "nominal_capacity": 4.8,
                    "nominal_voltage": 48,
                    "usable_capacity": 4.56,
                    "cycle_life": 6000,
                    "battery_type": "rack-mounted",
                    "communication_protocols": ["can", "rs485"],
                    "expandable": True,
                    "max_expandable_units": 16,
                    "warranty_years": 10,
                },
            }
        },
    )

    category: Literal["batteries"] = Field("batteries", description="Catalogue discriminator")
    battery: BatteryDetails = Field(..., description="Storage rating and optional details")
    buy_price: float = Field(..., ge=0, description="Purchase price; required for hardware tabs")


class BatteryUpdate(BatteryCreate):
    """Request body for ``PUT /api/v1/products/{id}``; the category cannot change."""


class BatteryResponse(BaseModel):
    """One battery row as the catalogue table and edit drawer consume it."""

    id: UUID = Field(..., description="Product UUID")
    category: Literal["batteries"] = Field("batteries", description="Catalogue discriminator")
    name: str
    sku: str
    brand: str
    spec: str = Field(..., description="Stored one-line storage summary")
    unit_price: float
    buy_price: Optional[float] = None
    stock: int
    status: ProductStatus
    updated_at: datetime
    battery: Optional[BatteryDetails] = Field(
        None,
        description="Storage rating plus the optional engineering block",
    )

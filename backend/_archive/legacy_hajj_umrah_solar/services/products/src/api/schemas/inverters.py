"""Inverter schemas.

``InverterCreate`` carries the required main-form fields nested under
``inverter`` exactly as ``InverterFormDrawer.tsx`` submits them
(``rated_output_power``, ``inverter_type``, ``phase_type``) plus the required
``buy_price``. The same ``InverterDetails`` block is used to shape the response,
because every stored inverter has those three values.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.services.products.src.api.schemas.common import ProductBase
from backend.services.products.src.domain.constants import (
    BatteryChemistry,
    InverterType,
    IpRating,
    PhaseType,
    ProductStatus,
)


class InverterDetails(BaseModel):
    """Inverter rating and the optional electrical block from "Additional info"."""

    model_config = ConfigDict(str_strip_whitespace=True)

    rated_output_power: float = Field(..., ge=0, description="Rated AC output, kW")
    inverter_type: InverterType = Field(..., description="On-grid, hybrid, off-grid or microinverter")
    phase_type: PhaseType = Field(..., description="Single-phase or three-phase")
    max_pv_input_power: Optional[float] = Field(None, ge=0, description="Maximum PV input, kW")
    max_pv_input_voltage: Optional[float] = Field(None, ge=0, description="Maximum PV input, volts")
    mppt_voltage_min: Optional[float] = Field(None, ge=0, description="Lower MPPT window bound, volts")
    mppt_voltage_max: Optional[float] = Field(None, ge=0, description="Upper MPPT window bound, volts")
    mppt_count: Optional[int] = Field(None, ge=0, description="Number of MPPT trackers")
    max_pv_input_current: Optional[float] = Field(None, ge=0, description="Maximum PV input, amps")
    battery_compatible: Optional[bool] = Field(None, description="Battery input present")
    parallel_capable: Optional[bool] = Field(None, description="Supports parallel operation")
    battery_chemistries: Optional[list[BatteryChemistry]] = Field(
        None,
        description="Chemistries the battery input accepts",
    )
    battery_voltage_min: Optional[float] = Field(None, ge=0, description="Battery voltage min, volts")
    battery_voltage_max: Optional[float] = Field(None, ge=0, description="Battery voltage max, volts")
    max_charging_power: Optional[float] = Field(None, ge=0, description="Maximum charge power, kW")
    max_discharging_power: Optional[float] = Field(None, ge=0, description="Maximum discharge power, kW")
    peak_efficiency: Optional[float] = Field(None, ge=0, le=100, description="Peak efficiency, percent")
    ip_rating: Optional[IpRating] = Field(None, description="Ingress protection rating")
    warranty_years: Optional[int] = Field(None, ge=0, description="Warranty length, years")
    manufacturing_country: Optional[str] = Field(None, max_length=80)
    images: Optional[list[str]] = Field(
        None,
        description="Gallery payload; persisted once the image upload endpoint ships",
    )
    datasheet_url: Optional[str] = Field(None, max_length=2048)
    description: Optional[str] = Field(None, max_length=2000)

    @model_validator(mode="after")
    def _validate_ranges(self) -> "InverterDetails":
        """Mirror the CHECK constraints on ``product_inverter_specs``."""
        if (
            self.mppt_voltage_min is not None
            and self.mppt_voltage_max is not None
            and self.mppt_voltage_min > self.mppt_voltage_max
        ):
            raise ValueError("mppt_voltage_min must not exceed mppt_voltage_max")

        if (
            self.battery_voltage_min is not None
            and self.battery_voltage_max is not None
            and self.battery_voltage_min > self.battery_voltage_max
        ):
            raise ValueError("battery_voltage_min must not exceed battery_voltage_max")

        return self


class InverterCreate(ProductBase):
    """Request body for ``POST /api/v1/products`` on the inverter tab."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "category": "inverters",
                "name": "SUN2000 10KTL",
                "sku": "HUA-10KTL",
                "brand": "Huawei",
                "unit_price": 1450,
                "buy_price": 1210,
                "stock": 14,
                "status": "active",
                "inverter": {
                    "rated_output_power": 10,
                    "inverter_type": "hybrid",
                    "phase_type": "three-phase",
                    "max_pv_input_power": 15,
                    "mppt_voltage_min": 200,
                    "mppt_voltage_max": 1000,
                    "battery_chemistries": ["lfp", "lithium-ion"],
                    "peak_efficiency": 98.4,
                    "ip_rating": "ip66",
                    "warranty_years": 10,
                },
            }
        },
    )

    category: Literal["inverters"] = Field("inverters", description="Catalogue discriminator")
    inverter: InverterDetails = Field(..., description="Inverter rating and optional details")
    buy_price: float = Field(..., ge=0, description="Purchase price; required for hardware tabs")


class InverterUpdate(InverterCreate):
    """Request body for ``PUT /api/v1/products/{id}``; the category cannot change."""


class InverterResponse(BaseModel):
    """One inverter row as the catalogue table and edit drawer consume it."""

    id: UUID = Field(..., description="Product UUID")
    category: Literal["inverters"] = Field("inverters", description="Catalogue discriminator")
    name: str
    sku: str
    brand: str
    spec: str = Field(..., description="Stored one-line rating summary")
    unit_price: float
    buy_price: Optional[float] = None
    stock: int
    status: ProductStatus
    updated_at: datetime
    inverter: Optional[InverterDetails] = Field(
        None,
        description="Rating plus the optional electrical block",
    )

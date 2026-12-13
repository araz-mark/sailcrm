"""Battery category handler.

``BatteryHandler`` is the only place that knows how a battery is split across
``products``, ``product_battery_specs`` and ``product_images``:

* ``battery_chemistry``, ``nominal_capacity_kwh`` and ``nominal_voltage_v`` are
  required base columns, because the category-conditional CHECK on ``products``
  needs them;
* every "Additional info" field lives on the detail table and keeps the unit
  suffix from migration ``w8x9y0z1a2b3`` (``_kwh``, ``_pct``, ``_a``, ``_kw``,
  ``_c``);
* the form's gallery has no column on the detail table, so its first entry is
  stored as the cover row (position 0) of ``product_images``.

``describe_spec`` rebuilds the "Storage" line the table shows, mirroring
``describeBattery`` in the frontend so the row looks the same before and after
a page refresh: ``4.8 kWh · 48 V · LiFePO₄ (LFP)``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping, Optional

from backend.libs.common.exceptions import ValidationException
from backend.services.products.src.domain.constants import (
    BATTERY_CHEMISTRY_LABELS,
    CATEGORY_DETAIL_TABLES,
    BatteryChemistry,
    BatteryType,
    CommunicationProtocol,
    ProductCategory,
)
from backend.services.products.src.domain.models import BatteryDetails

# Domain field -> column on ``product_battery_specs``. ``images`` is absent on
# purpose: it is the cover row of ``product_images``, not a detail column.
_DETAIL_COLUMNS: dict[str, str] = {
    "usable_capacity": "usable_capacity_kwh",
    "depth_of_discharge": "depth_of_discharge_pct",
    "max_charging_current": "max_charging_current_a",
    "max_discharging_current": "max_discharging_current_a",
    "max_charging_power": "max_charging_power_kw",
    "max_discharging_power": "max_discharging_power_kw",
    "cycle_life": "cycle_life",
    "round_trip_efficiency": "round_trip_efficiency_pct",
    "battery_type": "battery_type",
    "expandable": "expandable",
    "max_expandable_units": "max_expandable_units",
    "warranty_years": "warranty_years",
    "operating_temperature_min": "operating_temperature_min_c",
    "operating_temperature_max": "operating_temperature_max_c",
    "compatible_inverter_models": "compatible_inverter_models",
    "communication_protocols": "communication_protocols",
    "manufacturing_country": "manufacturing_country",
    "datasheet_url": "datasheet_url",
}

# Percent columns are bounded 0–100 by the ``product_battery_specs`` CHECK.
_PERCENT_FIELDS = ("depth_of_discharge", "round_trip_efficiency")

# Electrical columns share one rule: a battery cannot be rated below zero.
_NON_NEGATIVE_DECIMALS = (
    "usable_capacity",
    "max_charging_current",
    "max_discharging_current",
    "max_charging_power",
    "max_discharging_power",
)

_NON_NEGATIVE_INTS = ("cycle_life", "max_expandable_units", "warranty_years")

_CHEMISTRIES = frozenset(chemistry.value for chemistry in BatteryChemistry)
_BATTERY_TYPES = frozenset(battery_type.value for battery_type in BatteryType)
_PROTOCOLS = frozenset(protocol.value for protocol in CommunicationProtocol)


def _to_decimal(value: Any) -> Optional[Decimal]:
    """Accept a ``Decimal`` from psycopg or the string form from a test double."""
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _required_decimal(value: Any) -> Decimal:
    """A column the CHECK constraint keeps non-null on every stored battery."""
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _format_number(value: Decimal) -> str:
    """Render ``4.800`` as ``4.8`` and ``48.000`` as ``48``."""
    return format(Decimal(value).normalize(), "f")


class BatteryHandler:
    """Detail-table behaviour for the batteries tab."""

    category: str = ProductCategory.BATTERIES.value
    detail_table: str = CATEGORY_DETAIL_TABLES[ProductCategory.BATTERIES.value]
    payload_field: str = "battery"
    # The battery form's first gallery image becomes the catalogue cover.
    stores_cover_image: bool = True

    def validate(self, details: BatteryDetails) -> None:
        """Re-check the invariants the CHECK constraints rely on.

        The Pydantic schema already rejects these, but the service is also
        called from tests and future importers that bypass the API layer.
        """
        if details.chemistry not in _CHEMISTRIES:
            raise ValidationException(
                "Unknown battery chemistry",
                field="battery.chemistry",
                details={"chemistry": details.chemistry},
            )

        for field in ("nominal_capacity", "nominal_voltage"):
            if getattr(details, field) < 0:
                raise ValidationException(
                    f"{field} must be zero or greater",
                    field=f"battery.{field}",
                )

        for field in _PERCENT_FIELDS:
            value = getattr(details, field)
            if value is not None and not (Decimal(0) <= value <= Decimal(100)):
                raise ValidationException(
                    f"{field} must be between 0 and 100",
                    field=f"battery.{field}",
                )

        for field in _NON_NEGATIVE_DECIMALS:
            value = getattr(details, field)
            if value is not None and value < 0:
                raise ValidationException(
                    f"{field} must be zero or greater",
                    field=f"battery.{field}",
                )

        for field in _NON_NEGATIVE_INTS:
            value = getattr(details, field)
            if value is not None and value < 0:
                raise ValidationException(
                    f"{field} must be zero or greater",
                    field=f"battery.{field}",
                )

        if (
            details.operating_temperature_min is not None
            and details.operating_temperature_max is not None
            and details.operating_temperature_min > details.operating_temperature_max
        ):
            raise ValidationException(
                "operating_temperature_min must not exceed operating_temperature_max",
                field="battery.operating_temperature_min",
            )

        if details.battery_type is not None and details.battery_type not in _BATTERY_TYPES:
            raise ValidationException(
                "Unknown battery type",
                field="battery.battery_type",
                details={"battery_type": details.battery_type},
            )

        for protocol in details.communication_protocols or ():
            if protocol not in _PROTOCOLS:
                raise ValidationException(
                    "Unknown communication protocol",
                    field="battery.communication_protocols",
                    details={"protocol": protocol},
                )

        for model in details.compatible_inverter_models or ():
            if not model.strip():
                raise ValidationException(
                    "Compatible inverter model numbers must not be blank",
                    field="battery.compatible_inverter_models",
                )

    def describe_spec(self, details: BatteryDetails) -> str:
        """Build the stored one-line storage, e.g. ``4.8 kWh · 48 V · LiFePO₄ (LFP)``.

        The capacity and voltage are always rendered, even at 0, so the line can
        never come out empty — ``ck_products_spec_not_blank`` would reject it.
        """
        return " · ".join(
            (
                f"{_format_number(details.nominal_capacity)} kWh",
                f"{_format_number(details.nominal_voltage)} V",
                BATTERY_CHEMISTRY_LABELS.get(details.chemistry, details.chemistry),
            )
        )

    def cover_image(self, details: BatteryDetails) -> Optional[str]:
        """The gallery's first image, stored as the cover row."""
        if not details.images:
            return None
        return details.images[0]

    def base_values(self, details: BatteryDetails) -> dict[str, Any]:
        """Columns the handler owns on the shared ``products`` row."""
        return {
            "battery_chemistry": details.chemistry,
            "nominal_capacity_kwh": details.nominal_capacity,
            "nominal_voltage_v": details.nominal_voltage,
        }

    def detail_values(self, details: BatteryDetails) -> dict[str, Any]:
        """Detail columns that were actually filled in; blanks stay NULL.

        ``expandable = False`` is a real answer and therefore survives, which is
        why the skip tests ``None`` instead of falsiness.
        """
        values: dict[str, Any] = {}

        for field, column in _DETAIL_COLUMNS.items():
            value = getattr(details, field)
            if value is None:
                continue
            values[column] = list(value) if isinstance(value, tuple) else value

        return values

    def from_rows(
        self,
        base_row: Mapping[str, Any],
        detail_row: Optional[Mapping[str, Any]],
        cover_image: Optional[str] = None,
    ) -> BatteryDetails:
        """Rebuild the domain block from a base row, its detail row and its cover."""
        detail = detail_row or {}

        return BatteryDetails(
            chemistry=base_row["battery_chemistry"],
            nominal_capacity=_required_decimal(base_row["nominal_capacity_kwh"]),
            nominal_voltage=_required_decimal(base_row["nominal_voltage_v"]),
            usable_capacity=_to_decimal(detail.get("usable_capacity_kwh")),
            depth_of_discharge=_to_decimal(detail.get("depth_of_discharge_pct")),
            max_charging_current=_to_decimal(detail.get("max_charging_current_a")),
            max_discharging_current=_to_decimal(detail.get("max_discharging_current_a")),
            max_charging_power=_to_decimal(detail.get("max_charging_power_kw")),
            max_discharging_power=_to_decimal(detail.get("max_discharging_power_kw")),
            cycle_life=detail.get("cycle_life"),
            round_trip_efficiency=_to_decimal(detail.get("round_trip_efficiency_pct")),
            battery_type=detail.get("battery_type"),
            expandable=detail.get("expandable"),
            max_expandable_units=detail.get("max_expandable_units"),
            warranty_years=detail.get("warranty_years"),
            operating_temperature_min=_to_decimal(
                detail.get("operating_temperature_min_c")
            ),
            operating_temperature_max=_to_decimal(
                detail.get("operating_temperature_max_c")
            ),
            compatible_inverter_models=(
                tuple(detail["compatible_inverter_models"])
                if detail.get("compatible_inverter_models")
                else None
            ),
            communication_protocols=(
                tuple(detail["communication_protocols"])
                if detail.get("communication_protocols")
                else None
            ),
            manufacturing_country=detail.get("manufacturing_country"),
            images=(cover_image,) if cover_image else None,
            datasheet_url=detail.get("datasheet_url"),
        )

"""Inverter category handler.

``InverterHandler`` is the only place that knows how an inverter is split
between the ``products`` base row and ``product_inverter_specs``:

* the three main-form fields (``rated_output_power_kw``, ``inverter_type``,
  ``phase_type``) are required base columns, because the category-conditional
  CHECK on ``products`` needs them;
* every "Additional info" field lives on the detail table and keeps the unit
  suffix from migration ``w8x9y0z1a2b3`` (``_kw``, ``_v``, ``_a``, ``_pct``).

``describe_spec`` rebuilds the "Rating" line the table shows, mirroring
``describeInverter`` in the frontend so the row looks the same before and after
a page refresh.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping, Optional

from backend.libs.common.exceptions import ValidationException
from backend.services.products.src.domain.constants import (
    CATEGORY_DETAIL_TABLES,
    INVERTER_TYPE_LABELS,
    PHASE_TYPE_LABELS,
    ProductCategory,
)
from backend.services.products.src.domain.models import InverterDetails

# Domain field -> column on ``product_inverter_specs``.
_DETAIL_COLUMNS: dict[str, str] = {
    "max_pv_input_power": "max_pv_input_power_kw",
    "max_pv_input_voltage": "max_pv_input_voltage_v",
    "mppt_voltage_min": "mppt_voltage_min_v",
    "mppt_voltage_max": "mppt_voltage_max_v",
    "mppt_count": "mppt_count",
    "max_pv_input_current": "max_pv_input_current_a",
    "battery_compatible": "battery_compatible",
    "parallel_capable": "parallel_capable",
    "battery_chemistries": "battery_chemistries",
    "battery_voltage_min": "battery_voltage_min_v",
    "battery_voltage_max": "battery_voltage_max_v",
    "max_charging_power": "max_charging_power_kw",
    "max_discharging_power": "max_discharging_power_kw",
    "peak_efficiency": "peak_efficiency_pct",
    "ip_rating": "ip_rating",
    "warranty_years": "warranty_years",
    "manufacturing_country": "manufacturing_country",
    "datasheet_url": "datasheet_url",
}


def _to_decimal(value: Any) -> Optional[Decimal]:
    """Accept a ``Decimal`` from psycopg or the string form from a test double."""
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _format_number(value: Decimal) -> str:
    """Render ``10.000`` as ``10`` and ``7.500`` as ``7.5``."""
    return format(Decimal(value).normalize(), "f")


def _label(labels: dict[str, str], value: str) -> str:
    return labels.get(value, value)


class InverterHandler:
    """Detail-table behaviour for the inverters tab."""

    category: str = ProductCategory.INVERTERS.value
    detail_table: str = CATEGORY_DETAIL_TABLES[ProductCategory.INVERTERS.value]
    payload_field: str = "inverter"
    # Inverters capture a gallery, not one cover image; nothing is written to
    # ``product_images`` until the upload endpoint ships.
    stores_cover_image: bool = False

    def validate(self, details: InverterDetails) -> None:
        """Re-check the invariants the CHECK constraints rely on.

        The Pydantic schema already rejects these, but the service is also
        called from tests and future importers that bypass the API layer.
        """
        if (
            details.mppt_voltage_min is not None
            and details.mppt_voltage_max is not None
            and details.mppt_voltage_min > details.mppt_voltage_max
        ):
            raise ValidationException(
                "mppt_voltage_min must not exceed mppt_voltage_max",
                field="inverter.mppt_voltage_min",
            )

        if (
            details.battery_voltage_min is not None
            and details.battery_voltage_max is not None
            and details.battery_voltage_min > details.battery_voltage_max
        ):
            raise ValidationException(
                "battery_voltage_min must not exceed battery_voltage_max",
                field="inverter.battery_voltage_min",
            )

    def describe_spec(self, details: InverterDetails) -> str:
        """Build the stored one-line rating, e.g. ``10 kW · Hybrid · Three Phase``."""
        return " · ".join(
            (
                f"{_format_number(details.rated_output_power)} kW",
                _label(INVERTER_TYPE_LABELS, details.inverter_type),
                _label(PHASE_TYPE_LABELS, details.phase_type),
            )
        )

    def cover_image(self, details: InverterDetails) -> Optional[str]:
        """Inverters have no cover row to write."""
        return None

    def base_values(self, details: InverterDetails) -> dict[str, Any]:
        """Columns the handler owns on the shared ``products`` row."""
        return {
            "rated_output_power_kw": details.rated_output_power,
            "inverter_type": details.inverter_type,
            "phase_type": details.phase_type,
        }

    def detail_values(self, details: InverterDetails) -> dict[str, Any]:
        """Detail columns that were actually filled in; blanks stay NULL."""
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
    ) -> InverterDetails:
        """Rebuild the domain block from a base row plus its optional detail row."""
        detail = detail_row or {}

        return InverterDetails(
            rated_output_power=_to_decimal(base_row["rated_output_power_kw"]),
            inverter_type=base_row["inverter_type"],
            phase_type=base_row["phase_type"],
            max_pv_input_power=_to_decimal(detail.get("max_pv_input_power_kw")),
            max_pv_input_voltage=_to_decimal(detail.get("max_pv_input_voltage_v")),
            mppt_voltage_min=_to_decimal(detail.get("mppt_voltage_min_v")),
            mppt_voltage_max=_to_decimal(detail.get("mppt_voltage_max_v")),
            mppt_count=detail.get("mppt_count"),
            max_pv_input_current=_to_decimal(detail.get("max_pv_input_current_a")),
            battery_compatible=detail.get("battery_compatible"),
            parallel_capable=detail.get("parallel_capable"),
            battery_chemistries=(
                tuple(detail["battery_chemistries"])
                if detail.get("battery_chemistries")
                else None
            ),
            battery_voltage_min=_to_decimal(detail.get("battery_voltage_min_v")),
            battery_voltage_max=_to_decimal(detail.get("battery_voltage_max_v")),
            max_charging_power=_to_decimal(detail.get("max_charging_power_kw")),
            max_discharging_power=_to_decimal(detail.get("max_discharging_power_kw")),
            peak_efficiency=_to_decimal(detail.get("peak_efficiency_pct")),
            ip_rating=detail.get("ip_rating"),
            warranty_years=detail.get("warranty_years"),
            manufacturing_country=detail.get("manufacturing_country"),
            datasheet_url=detail.get("datasheet_url"),
        )

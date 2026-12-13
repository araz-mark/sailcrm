"""Panel category handler.

``PanelHandler`` is the only place that knows how a panel is split across
``products``, ``product_panel_specs`` and ``product_images``:

* ``rated_power_w`` is a required base column, because the category-conditional
  CHECK on ``products`` needs it;
* every "Additional info" field lives on the detail table and keeps the unit
  suffix from migration ``w8x9y0z1a2b3`` (``_pct``, ``_kg``, ``_v``, ``_a``);
* the form's single image URL has no column on the detail table, so it is
  stored as the cover row (position 0) of ``product_images``.

``describe_spec`` rebuilds the "Capacity" line the table shows, mirroring
``describePanel`` in the frontend so the row looks the same before and after a
page refresh: ``580 W · N-type TOPCon · bifacial``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping, Optional

from backend.libs.common.exceptions import ValidationException
from backend.services.products.src.domain.constants import (
    CATEGORY_DETAIL_TABLES,
    ProductCategory,
)
from backend.services.products.src.domain.models import PanelDetails

# Domain field -> column on ``product_panel_specs``. ``image_url`` is absent on
# purpose: it is the cover row of ``product_images``, not a detail column.
_DETAIL_COLUMNS: dict[str, str] = {
    "cell_technology": "cell_technology",
    "panel_type": "panel_type",
    "efficiency": "efficiency_pct",
    "dimensions": "dimensions",
    "weight": "weight_kg",
    "manufacturing_country": "manufacturing_country",
    "voc": "voc_v",
    "vmp": "vmp_v",
    "isc": "isc_a",
    "imp": "imp_a",
    "warranty": "warranty",
    "datasheet_url": "datasheet_url",
}

# Electrical columns share one rule: a panel cannot be rated below zero.
_NON_NEGATIVE_FIELDS = ("weight", "voc", "vmp", "isc", "imp")


def _to_decimal(value: Any) -> Optional[Decimal]:
    """Accept a ``Decimal`` from psycopg or the string form from a test double."""
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


class PanelHandler:
    """Detail-table behaviour for the panels tab."""

    category: str = ProductCategory.PANELS.value
    detail_table: str = CATEGORY_DETAIL_TABLES[ProductCategory.PANELS.value]
    payload_field: str = "panel"
    stores_cover_image: bool = True

    def validate(self, details: PanelDetails) -> None:
        """Re-check the invariants the CHECK constraints rely on.

        The Pydantic schema already rejects these, but the service is also
        called from tests and future importers that bypass the API layer.
        """
        if details.rated_power < 0:
            raise ValidationException(
                "rated_power must be zero or greater",
                field="rated_power",
            )

        if details.efficiency is not None and not (
            Decimal(0) <= details.efficiency <= Decimal(100)
        ):
            raise ValidationException(
                "efficiency must be between 0 and 100",
                field="panel.efficiency",
            )

        for field in _NON_NEGATIVE_FIELDS:
            value = getattr(details, field)
            if value is not None and value < 0:
                raise ValidationException(
                    f"{field} must be zero or greater",
                    field=f"panel.{field}",
                )

    def describe_spec(self, details: PanelDetails) -> str:
        """Build the stored one-line capacity, e.g. ``580 W · N-type TOPCon · bifacial``.

        The rated power is always rendered, even at 0 W, so the line can never
        come out empty — ``ck_products_spec_not_blank`` would reject the row.
        """
        parts = [f"{details.rated_power} W"]

        if details.cell_technology:
            parts.append(details.cell_technology)
        if details.panel_type:
            parts.append(details.panel_type)

        return " · ".join(parts)

    def cover_image(self, details: PanelDetails) -> Optional[str]:
        """The form's single image URL, stored as the gallery's cover row."""
        return details.image_url

    def base_values(self, details: PanelDetails) -> dict[str, Any]:
        """Columns the handler owns on the shared ``products`` row."""
        return {"rated_power_w": details.rated_power}

    def detail_values(self, details: PanelDetails) -> dict[str, Any]:
        """Detail columns that were actually filled in; blanks stay NULL."""
        values: dict[str, Any] = {}

        for field, column in _DETAIL_COLUMNS.items():
            value = getattr(details, field)
            if value is None:
                continue
            values[column] = value

        return values

    def from_rows(
        self,
        base_row: Mapping[str, Any],
        detail_row: Optional[Mapping[str, Any]],
        cover_image: Optional[str] = None,
    ) -> PanelDetails:
        """Rebuild the domain block from a base row, its detail row and its cover."""
        detail = detail_row or {}

        return PanelDetails(
            rated_power=base_row["rated_power_w"],
            cell_technology=detail.get("cell_technology"),
            panel_type=detail.get("panel_type"),
            efficiency=_to_decimal(detail.get("efficiency_pct")),
            dimensions=detail.get("dimensions"),
            weight=_to_decimal(detail.get("weight_kg")),
            manufacturing_country=detail.get("manufacturing_country"),
            voc=_to_decimal(detail.get("voc_v")),
            vmp=_to_decimal(detail.get("vmp_v")),
            isc=_to_decimal(detail.get("isc_a")),
            imp=_to_decimal(detail.get("imp_a")),
            warranty=detail.get("warranty"),
            image_url=cover_image,
            datasheet_url=detail.get("datasheet_url"),
        )

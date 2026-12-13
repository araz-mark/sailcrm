"""Service (labour / scope) category handler.

Named ``offerings`` so it does not shadow the ``services`` package it lives in.
``ServiceHandler`` implements the ``CategoryHandler`` protocol for
``product_service_specs``:

* ``service_category``, ``service_subcategory`` and ``pricing_type`` are
  required base columns, because the category-conditional CHECK on ``products``
  needs them;
* every "Additional info" field lives on the detail table and keeps the unit
  suffix from migration ``w8x9y0z1a2b3`` (``_kw``);
* the form's gallery has no column on the detail table, so its first entry is
  stored as the cover row (position 0) of ``product_images``.

``describe_spec`` rebuilds the "Scope" line the table shows, mirroring
``describeService`` in the frontend so the row looks the same before and after
a page refresh: ``Residential · Fixed Price``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Mapping, Optional

from backend.libs.common.exceptions import ValidationException
from backend.services.products.src.domain.constants import (
    CATEGORY_DETAIL_TABLES,
    SERVICE_PRICING_TYPE_LABELS,
    SERVICE_SUBCATEGORY_BY_CATEGORY,
    SERVICE_SUBCATEGORY_LABELS,
    CustomerType,
    DurationUnit,
    ProductCategory,
    ServiceCategory,
    ServicePricingType,
    SystemType,
    WarrantyUnit,
)
from backend.services.products.src.domain.models import ServiceDetails

# Domain field -> column on ``product_service_specs``. ``images`` is absent on
# purpose: it is the cover row of ``product_images``, not a detail column.
_DETAIL_COLUMNS: dict[str, str] = {
    "customer_types": "customer_types",
    "system_types": "system_types",
    "min_system_capacity": "min_system_capacity_kw",
    "max_system_capacity": "max_system_capacity_kw",
    "service_areas": "service_areas",
    "estimated_duration": "estimated_duration",
    "duration_unit": "duration_unit",
    "warranty": "workmanship_warranty",
    "warranty_unit": "warranty_unit",
    "additional_terms": "additional_terms",
}

_SERVICE_CATEGORIES = frozenset(category.value for category in ServiceCategory)
_CUSTOMER_TYPES = frozenset(customer_type.value for customer_type in CustomerType)
_SYSTEM_TYPES = frozenset(system_type.value for system_type in SystemType)
_PRICING_TYPES = frozenset(pricing_type.value for pricing_type in ServicePricingType)
_DURATION_UNITS = frozenset(unit.value for unit in DurationUnit)
_WARRANTY_UNITS = frozenset(unit.value for unit in WarrantyUnit)

# A job cannot have a negative duration, warranty, or covered system size.
_NON_NEGATIVE_DECIMALS = (
    "min_system_capacity",
    "max_system_capacity",
    "estimated_duration",
    "warranty",
)


def _to_decimal(value: Any) -> Optional[Decimal]:
    """Accept a ``Decimal`` from psycopg or the string form from a test double."""
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


class ServiceHandler:
    """Detail-table behaviour for the services tab."""

    category: str = ProductCategory.SERVICES.value
    detail_table: str = CATEGORY_DETAIL_TABLES[ProductCategory.SERVICES.value]
    payload_field: str = "service"
    # The service form's first gallery image becomes the catalogue cover.
    stores_cover_image: bool = True

    def validate(self, details: ServiceDetails) -> None:
        """Re-check the invariants the CHECK constraints rely on.

        The Pydantic schema already rejects these, but the service is also
        called from tests and future importers that bypass the API layer.
        """
        if details.service_category not in _SERVICE_CATEGORIES:
            raise ValidationException(
                "Unknown service category",
                field="service_category",
                details={"service_category": details.service_category},
            )

        allowed_subcategories = SERVICE_SUBCATEGORY_BY_CATEGORY[details.service_category]
        if details.service_subcategory not in allowed_subcategories:
            raise ValidationException(
                f"service_subcategory must be one of: {', '.join(allowed_subcategories)}",
                field="service_subcategory",
                details={
                    "service_category": details.service_category,
                    "service_subcategory": details.service_subcategory,
                },
            )

        if details.pricing_type not in _PRICING_TYPES:
            raise ValidationException(
                "Unknown pricing type",
                field="pricing_type",
                details={"pricing_type": details.pricing_type},
            )

        for field in _NON_NEGATIVE_DECIMALS:
            value = getattr(details, field)
            if value is not None and value < 0:
                raise ValidationException(
                    f"{field} must be zero or greater",
                    field=f"service.{field}",
                )

        if (
            details.min_system_capacity is not None
            and details.max_system_capacity is not None
            and details.min_system_capacity > details.max_system_capacity
        ):
            raise ValidationException(
                "min_system_capacity must not exceed max_system_capacity",
                field="service.min_system_capacity",
            )

        if details.duration_unit is not None and details.duration_unit not in _DURATION_UNITS:
            raise ValidationException(
                "Unknown duration unit",
                field="service.duration_unit",
                details={"duration_unit": details.duration_unit},
            )

        if details.warranty_unit is not None and details.warranty_unit not in _WARRANTY_UNITS:
            raise ValidationException(
                "Unknown warranty unit",
                field="service.warranty_unit",
                details={"warranty_unit": details.warranty_unit},
            )

        for customer_type in details.customer_types or ():
            if customer_type not in _CUSTOMER_TYPES:
                raise ValidationException(
                    "Unknown customer type",
                    field="service.customer_types",
                    details={"customer_type": customer_type},
                )

        for system_type in details.system_types or ():
            if system_type not in _SYSTEM_TYPES:
                raise ValidationException(
                    "Unknown system type",
                    field="service.system_types",
                    details={"system_type": system_type},
                )

        for area in details.service_areas or ():
            if not area.strip():
                raise ValidationException(
                    "Service areas must not be blank",
                    field="service.service_areas",
                )

    def describe_spec(self, details: ServiceDetails) -> str:
        """Build the stored one-line scope, e.g. ``Residential · Fixed Price``.

        Both parts are required columns, so the line can never come out empty —
        ``ck_products_spec_not_blank`` would reject the row. The category is the
        last fallback in case a stored value ever loses its label.
        """
        parts = [
            SERVICE_SUBCATEGORY_LABELS.get(
                details.service_subcategory, details.service_subcategory
            ),
            SERVICE_PRICING_TYPE_LABELS.get(details.pricing_type, details.pricing_type),
        ]
        return " · ".join(part for part in parts if part) or details.service_category

    def cover_image(self, details: ServiceDetails) -> Optional[str]:
        """The gallery's first image, stored as the cover row."""
        if not details.images:
            return None
        return details.images[0]

    def base_values(self, details: ServiceDetails) -> dict[str, Any]:
        """Columns the handler owns on the shared ``products`` row."""
        return {
            "service_category": details.service_category,
            "service_subcategory": details.service_subcategory,
            "pricing_type": details.pricing_type,
        }

    def detail_values(self, details: ServiceDetails) -> dict[str, Any]:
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
    ) -> ServiceDetails:
        """Rebuild the domain block from a base row, its detail row and its cover."""
        detail = detail_row or {}

        return ServiceDetails(
            service_category=base_row["service_category"],
            service_subcategory=base_row["service_subcategory"],
            pricing_type=base_row["pricing_type"],
            customer_types=(
                tuple(detail["customer_types"]) if detail.get("customer_types") else None
            ),
            system_types=(
                tuple(detail["system_types"]) if detail.get("system_types") else None
            ),
            min_system_capacity=_to_decimal(detail.get("min_system_capacity_kw")),
            max_system_capacity=_to_decimal(detail.get("max_system_capacity_kw")),
            service_areas=(
                tuple(detail["service_areas"]) if detail.get("service_areas") else None
            ),
            estimated_duration=_to_decimal(detail.get("estimated_duration")),
            duration_unit=detail.get("duration_unit"),
            warranty=_to_decimal(detail.get("workmanship_warranty")),
            warranty_unit=detail.get("warranty_unit"),
            additional_terms=detail.get("additional_terms"),
            images=(cover_image,) if cover_image else None,
        )

"""Map psycopg constraint violations onto the platform's typed exceptions.

Repositories run the raw SQL, so they are the only layer that can tell a
duplicate SKU (``uq_products_tenant_category_sku``) from a constraint the form
should already have caught. Mapping here keeps the service layer raising
``HUPlatformException`` subclasses only, which is what the routers and the
service-level exception handler expect.
"""

from __future__ import annotations

from typing import NoReturn, Optional

from psycopg import errors as psycopg_errors

from backend.libs.common.exceptions import (
    BusinessLogicException,
    DatabaseException,
    ErrorCode,
    ValidationException,
)

_SKU_UNIQUE_INDEX = "uq_products_tenant_category_sku"
_BRAND_UNIQUE_INDEX = "uq_product_brands_tenant_category_name"

# Shop catalogue: SKUs identify stock tenant-wide, and the handle is the
# storefront's URL slug, so both need to point at the field the drawer draws.
_ECOMMERCE_SKU_UNIQUE_INDEX = "uq_ecommerce_product_variants_tenant_sku"
_ECOMMERCE_HANDLE_UNIQUE_INDEX = "uq_ecommerce_products_tenant_handle"


def _constraint_name(exc: Exception) -> Optional[str]:
    diag = getattr(exc, "diag", None)
    return getattr(diag, "constraint_name", None) if diag is not None else None


def raise_db_error(exc: Exception, *, context: str) -> NoReturn:
    """Re-raise ``exc`` as the exception type the API knows how to map.

    ``context`` is a human phrase ("Creating the product") so the log line and
    the 500 body say which statement failed without echoing the SQL.
    """
    if isinstance(exc, psycopg_errors.UniqueViolation):
        constraint = _constraint_name(exc)
        if constraint == _SKU_UNIQUE_INDEX:
            raise BusinessLogicException(
                "A product with this SKU already exists in this category",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
                details={"field": "sku"},
            ) from exc
        if constraint == _BRAND_UNIQUE_INDEX:
            raise BusinessLogicException(
                "This brand is already in the list for this category",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
                details={"field": "name"},
            ) from exc
        if constraint == _ECOMMERCE_SKU_UNIQUE_INDEX:
            raise BusinessLogicException(
                "A variant with this SKU already exists in this shop",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
                details={"field": "sku"},
            ) from exc
        if constraint == _ECOMMERCE_HANDLE_UNIQUE_INDEX:
            raise BusinessLogicException(
                "Another shop product already uses this handle",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
                details={"field": "handle"},
            ) from exc
        raise BusinessLogicException(
            "This product conflicts with an existing record",
            error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            details={"constraint": constraint},
        ) from exc

    if isinstance(exc, psycopg_errors.CheckViolation):
        raise ValidationException(
            "One of the values is outside the range the catalogue allows",
            details={"constraint": _constraint_name(exc)},
        ) from exc

    if isinstance(exc, psycopg_errors.ForeignKeyViolation):
        raise ValidationException(
            "The referenced record no longer exists",
            details={"constraint": _constraint_name(exc)},
        ) from exc

    if isinstance(exc, psycopg_errors.NotNullViolation):
        raise ValidationException(
            "A required product field is missing",
            details={"constraint": _constraint_name(exc)},
        ) from exc

    if isinstance(exc, psycopg_errors.InvalidTextRepresentation):
        raise ValidationException("A field has the wrong type or format") from exc

    raise DatabaseException(f"{context} failed") from exc

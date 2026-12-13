"""Orchestration for the tenant's manufacturer/brand list.

The service owns the transaction boundary the same way ``product_service``
does: one ``get_db_connection`` per call, one explicit ``commit()``, and the
pool wrapper rolls back when the block exits with an exception. It never
imports ``fastapi`` or the API schemas.

The list is a picker source, not a foreign key: ``products.brand`` keeps the
name it was sold under, so renaming or deleting a brand here never rewrites a
stored product.
"""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from backend.libs.common.exceptions import (
    BusinessLogicException,
    DatabaseException,
    ErrorCode,
    HUPlatformException,
    ValidationException,
)
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.products.src.domain.models import ProductBrand, ProductBrandPatch
from backend.services.products.src.repositories import brand_repository

logger = get_logger(__name__)


def _to_brand(row) -> ProductBrand:  # noqa: ANN001 - a psycopg dict row
    """Map a ``product_brands`` row onto the frozen domain object."""
    return ProductBrand(
        id=row["id"],
        category=row["category"],
        name=row["name"],
        is_active=row["is_active"],
    )


def _not_found(brand_id: UUID | str) -> BusinessLogicException:
    return BusinessLogicException(
        "Brand not found",
        error_code=ErrorCode.RESOURCE_NOT_FOUND,
        details={"brand_id": str(brand_id)},
    )


def _clean_name(name: Optional[str]) -> str:
    """Collapse surrounding and repeated whitespace so names dedupe cleanly."""
    return " ".join((name or "").split())


def _blank_name() -> ValidationException:
    return ValidationException("Brand name must not be blank", field="name")


class BrandService:
    """Read and write the brand vocabulary of one tenant."""

    async def list_brands(
        self,
        tenant_id: str,
        category: str,
        include_inactive: bool = False,
    ) -> tuple[ProductBrand, ...]:
        """Return one tab's brand names, alphabetical and active-only by default."""
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                rows = await brand_repository.list_for_category(
                    cur,
                    tenant_id,
                    category,
                    include_inactive=include_inactive,
                )
        return tuple(_to_brand(row) for row in rows)

    async def create_brand(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        category: str,
        name: str,
    ) -> ProductBrand:
        """Add one name to a tab; a duplicate within the tab is a 409."""
        cleaned = _clean_name(name)
        if not cleaned:
            raise _blank_name()

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    row = await brand_repository.insert(
                        cur,
                        tenant_id,
                        category,
                        cleaned,
                        actor_id,
                    )
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped to a 500 body
            logger.exception("Unexpected error creating a brand for %s", category)
            raise DatabaseException("Creating the brand failed") from exc

        return _to_brand(row)

    async def update_brand(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        brand_id: UUID | str,
        patch: ProductBrandPatch,
    ) -> ProductBrand:
        """Rename or hide one brand; a no-op patch returns the stored row."""
        values: dict[str, object] = {"updated_by": actor_id}
        if patch.name is not None:
            values["name"] = _clean_name(patch.name)
            if not values["name"]:
                raise _blank_name()
        if patch.is_active is not None:
            values["is_active"] = patch.is_active

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    row = await brand_repository.update(
                        cur,
                        tenant_id,
                        brand_id,
                        values,
                    )
                    if row is None:
                        raise _not_found(brand_id)
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped to a 500 body
            logger.exception("Unexpected error updating brand %s", brand_id)
            raise DatabaseException("Updating the brand failed") from exc

        return _to_brand(row)

    async def delete_brand(self, tenant_id: str, brand_id: UUID | str) -> None:
        """Remove one brand from the tenant's pickers (stored products keep theirs)."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    deleted = await brand_repository.delete(cur, tenant_id, brand_id)
                    if not deleted:
                        raise _not_found(brand_id)
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped to a 500 body
            logger.exception("Unexpected error deleting brand %s", brand_id)
            raise DatabaseException("Deleting the brand failed") from exc


_brand_service: Optional[BrandService] = None


def get_brand_service() -> BrandService:
    """FastAPI dependency: one stateless service instance per process."""
    global _brand_service
    if _brand_service is None:
        _brand_service = BrandService()
    return _brand_service

"""Catalogue orchestration shared by every category.

The service owns the transaction boundary: one ``get_db_connection`` call per
request, one explicit ``commit()`` at the end, and a rollback on any error (the
pool wrapper in ``libs.db.connection`` rolls back when the context exits with an
exception). Category behaviour is delegated to ``services/registry.py`` so there
is no ``if category == ...`` chain here.

It never imports ``fastapi`` or the API schemas: routers translate schemas into
the frozen dataclasses in ``domain/models.py`` and back.
"""

from __future__ import annotations

import asyncio
from typing import Any, Mapping, Optional
from uuid import UUID

from psycopg import AsyncCursor

from backend.libs.common.exceptions import (
    BusinessLogicException,
    DatabaseException,
    ErrorCode,
    HUPlatformException,
    ValidationException,
)
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.products.src.adapters.media_storage import (
    get_product_image_storage,
)
from backend.services.products.src.domain.models import (
    ImageUploadFile,
    Product,
    ProductAggregate,
    ProductInput,
    ProductPage,
    ProductQuery,
    StoredImage,
)
from backend.services.products.src.repositories import (
    category_repository,
    image_repository,
    product_repository,
)
from backend.services.products.src.services.registry import (
    CategoryHandler,
    find_category_handler,
    get_category_handler,
)

logger = get_logger(__name__)


def _row_to_product(row: Mapping[str, Any]) -> Product:
    """Map a ``products`` row onto the shared part of the domain model."""
    return Product(
        category=row["category"],
        name=row["name"],
        sku=row["sku"],
        brand=row["brand"],
        spec=row["spec"],
        unit_price=row["unit_price"],
        buy_price=row["buy_price"],
        stock=row["stock"],
        status=row["status"],
        description=row["description"],
    )


def _not_found(product_id: UUID | str) -> BusinessLogicException:
    return BusinessLogicException(
        "Product not found",
        error_code=ErrorCode.RESOURCE_NOT_FOUND,
        details={"product_id": str(product_id)},
    )


class ProductService:
    """Read and write the tenant catalogue."""

    def _to_aggregate(
        self,
        row: Mapping[str, Any],
        handler: Optional[CategoryHandler],
        detail_row: Optional[Mapping[str, Any]],
        cover_image: Optional[str] = None,
    ) -> ProductAggregate:
        """Rebuild one stored product, including its category block.

        The block a handler returns belongs on the aggregate field the handler
        names (``inverter``, ``panel``, ...), so registering a category never
        touches this constructor. ``detail_row`` may be ``None``: the values the
        category requires live on the base row, only "Additional info" does not.
        """
        block = (
            handler.from_rows(row, detail_row, cover_image)
            if handler is not None
            else None
        )
        block_fields = (
            {handler.payload_field: block}
            if handler is not None and block is not None
            else {}
        )

        return ProductAggregate(
            id=row["id"],
            product=_row_to_product(row),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            **block_fields,
        )

    async def list_products(self, query: ProductQuery) -> ProductPage:
        """Return one page of a category plus the filtered total."""
        handler = find_category_handler(query.category)

        async with get_db_connection(query.tenant_id) as conn:
            async with conn.cursor() as cur:
                rows, total = await product_repository.list_page(cur, query)

                details_by_id: dict[UUID, Mapping[str, Any]] = {}
                covers_by_id: dict[UUID, str] = {}
                if handler is not None and handler.detail_table and rows:
                    product_ids = [row["id"] for row in rows]
                    details_by_id = await category_repository.load_many(
                        cur,
                        handler.detail_table,
                        query.tenant_id,
                        product_ids,
                    )
                    if handler.stores_cover_image:
                        covers_by_id = await image_repository.load_covers(
                            cur, query.tenant_id, product_ids
                        )

        # Signing happens after the connection closes so storage latency never
        # holds a database session open.
        covers_by_id = await self._display_covers(query.tenant_id, covers_by_id)

        items = tuple(
            self._to_aggregate(
                row,
                handler,
                details_by_id.get(row["id"]),
                covers_by_id.get(row["id"]),
            )
            for row in rows
        )
        return ProductPage(items=items, total=total)

    async def get_product(self, tenant_id: str, product_id: UUID | str) -> ProductAggregate:
        """Return one product with its category block, or raise not-found."""
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                row = await product_repository.get(cur, tenant_id, product_id)
                if row is None:
                    raise _not_found(product_id)

                handler = find_category_handler(row["category"])
                detail_row = None
                cover_image = None
                if handler is not None:
                    # Packages have no detail table, so only the cover is read.
                    if handler.detail_table:
                        detail_row = await category_repository.load(
                            cur, handler.detail_table, tenant_id, product_id
                        )
                    if handler.stores_cover_image:
                        cover_image = await image_repository.load_cover(
                            cur, tenant_id, product_id
                        )

        cover_image = await self._display_cover(tenant_id, cover_image)
        return self._to_aggregate(row, handler, detail_row, cover_image)

    async def create_product(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        payload: ProductInput,
    ) -> ProductAggregate:
        """Insert the base row, its detail row and any cover image in one transaction."""
        product = payload.product
        handler = get_category_handler(product.category)
        details = self._require_details(payload, handler)
        handler.validate(details)
        # Normalised before the transaction opens: a malformed or foreign image
        # value should fail before any row is written.
        cover_image = self._stored_cover(tenant_id, handler, details)

        values: dict[str, Any] = {
            "tenant_id": tenant_id,
            "category": product.category,
            "name": product.name,
            "sku": product.sku,
            "brand": product.brand,
            "spec": handler.describe_spec(details),
            "description": product.description,
            "status": product.status,
            "stock": product.stock,
            "unit_price": product.unit_price,
            "buy_price": product.buy_price,
            "created_by": actor_id,
            "updated_by": actor_id,
        }
        values.update(handler.base_values(details))

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    row = await product_repository.insert(cur, values)
                    detail_row = None
                    if handler.detail_table:
                        detail_row = await category_repository.upsert(
                            cur,
                            handler.detail_table,
                            tenant_id,
                            row["id"],
                            handler.detail_values(details),
                        )
                    if handler.stores_cover_image:
                        await self._store_cover(
                            cur, tenant_id, row["id"], cover_image
                        )
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped to a 500 body
            logger.exception("Unexpected error creating a %s product", product.category)
            raise DatabaseException("Creating the product failed") from exc

        return self._to_aggregate(
            row,
            handler,
            detail_row,
            await self._display_cover(tenant_id, cover_image),
        )

    async def update_product(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        product_id: UUID | str,
        payload: ProductInput,
    ) -> ProductAggregate:
        """Patch the base row and upsert or clear the detail and cover rows."""
        product = payload.product
        handler = get_category_handler(product.category)
        details = self._require_details(payload, handler)
        handler.validate(details)
        cover_image = self._stored_cover(tenant_id, handler, details)
        previous_cover: Optional[str] = None

        values: dict[str, Any] = {
            "name": product.name,
            "sku": product.sku,
            "brand": product.brand,
            "spec": handler.describe_spec(details),
            "description": product.description,
            "status": product.status,
            "stock": product.stock,
            "unit_price": product.unit_price,
            "buy_price": product.buy_price,
            "updated_by": actor_id,
        }
        values.update(handler.base_values(details))
        detail_values = handler.detail_values(details)
        detail_row = None

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    existing = await product_repository.get(cur, tenant_id, product_id)
                    if existing is None:
                        raise _not_found(product_id)
                    if existing["category"] != product.category:
                        raise ValidationException(
                            "A product cannot move to another category",
                            field="category",
                            details={
                                "category": product.category,
                                "stored_category": existing["category"],
                            },
                        )

                    row = await product_repository.update(
                        cur, tenant_id, product_id, values
                    )
                    if row is None:
                        raise _not_found(product_id)

                    if handler.detail_table:
                        if detail_values:
                            detail_row = await category_repository.upsert(
                                cur,
                                handler.detail_table,
                                tenant_id,
                                product_id,
                                detail_values,
                            )
                        else:
                            # The "Additional info" toggle was emptied: drop the row
                            # so it cannot come back as stale values.
                            await category_repository.delete(
                                cur, handler.detail_table, tenant_id, product_id
                            )
                            detail_row = None

                    if handler.stores_cover_image:
                        # Read the old key first so the replaced object can be
                        # removed once the new row is committed.
                        previous_cover = await image_repository.load_cover(
                            cur, tenant_id, product_id
                        )
                        await self._store_cover(
                            cur, tenant_id, product_id, cover_image
                        )
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped to a 500 body
            logger.exception("Unexpected error updating product %s", product_id)
            raise DatabaseException("Updating the product failed") from exc

        if previous_cover is not None and previous_cover != cover_image:
            await get_product_image_storage().delete_image(previous_cover)

        return self._to_aggregate(
            row,
            handler,
            detail_row,
            await self._display_cover(tenant_id, cover_image),
        )

    async def delete_product(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        product_id: UUID | str,
    ) -> None:
        """Soft delete so the SKU is free for the same tab again."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    deleted = await product_repository.soft_delete(
                        cur, tenant_id, product_id, actor_id
                    )
                    if deleted is None:
                        raise _not_found(product_id)
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped to a 500 body
            logger.exception("Unexpected error deleting product %s", product_id)
            raise DatabaseException("Deleting the product failed") from exc

    async def upload_image(
        self,
        tenant_id: str,
        upload: ImageUploadFile,
    ) -> StoredImage:
        """Store one catalogue image and return its key plus a display URL.

        The form uploads before the product exists, so nothing is written to
        ``product_images`` here; the returned value travels back in the body.
        """
        return await get_product_image_storage().upload_image(
            tenant_id=tenant_id,
            upload=upload,
        )

    @staticmethod
    def _stored_cover(
        tenant_id: str,
        handler: CategoryHandler,
        details: Any,
    ) -> Optional[str]:
        """Turn the form's image value into the object key to persist."""
        if not handler.stores_cover_image:
            return None
        return get_product_image_storage().stored_value(
            handler.cover_image(details),
            tenant_id=tenant_id,
        )

    @staticmethod
    async def _display_cover(tenant_id: str, stored: Optional[str]) -> Optional[str]:
        """Swap a stored image value for a URL the browser can render."""
        if not stored:
            return None
        return await get_product_image_storage().display_url(
            stored,
            tenant_id=tenant_id,
        )

    async def _display_covers(
        self,
        tenant_id: str,
        covers: Mapping[UUID, str],
    ) -> dict[UUID, str]:
        """Resolve a page of covers in parallel so a list stays one round trip."""
        if not covers:
            return {}

        ids = list(covers.keys())
        urls = await asyncio.gather(
            *(self._display_cover(tenant_id, covers[product_id]) for product_id in ids)
        )
        return {
            product_id: url
            for product_id, url in zip(ids, urls)
            if url is not None
        }

    @staticmethod
    async def _store_cover(
        cur: AsyncCursor,
        tenant_id: str,
        product_id: UUID | str,
        stored_cover: Optional[str],
    ) -> None:
        """Write the already-normalised image value, or drop a cleared field."""
        if stored_cover:
            await image_repository.upsert_cover(
                cur, tenant_id, product_id, stored_cover
            )
        else:
            await image_repository.delete_cover(cur, tenant_id, product_id)

    @staticmethod
    def _require_details(payload: ProductInput, handler: CategoryHandler) -> Any:
        """Every registered category keeps its block on the input under its own field."""
        details = getattr(payload, handler.payload_field)
        if details is None:
            raise ValidationException(
                f"{payload.product.category} products need their detail block",
                field=handler.payload_field,
            )
        return details


_product_service: Optional[ProductService] = None


def get_product_service() -> ProductService:
    """FastAPI dependency: one stateless service instance per process."""
    global _product_service
    if _product_service is None:
        _product_service = ProductService()
    return _product_service

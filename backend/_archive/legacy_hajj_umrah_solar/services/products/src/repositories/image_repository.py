"""Cover-image access for ``product_images``.

The panel form captures one image, uploaded through
``POST /api/v1/products/images`` before the product is saved.
``product_panel_specs`` has no URL column, and migration
``w8x9y0z1a2b3`` already models galleries as ``product_images`` rows ordered
by ``position``, so the single image is stored as the cover row (position 0).
Galleries (positions 1+) stay unused until a form binds more than one image.

Every statement filters on ``tenant_id``; the app connects as a BYPASSRLS role,
so that filter is the real isolation.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional
from uuid import UUID

from psycopg import AsyncCursor

from backend.services.products.src.domain.constants import COVER_IMAGE_POSITION
from backend.services.products.src.repositories.errors import raise_db_error


async def load_covers(
    cur: AsyncCursor,
    tenant_id: str,
    product_ids: Iterable[UUID | str],
) -> dict[UUID, str]:
    """Return ``{product_id: cover_url}`` for a page of products in one query."""
    ids = [str(product_id) for product_id in product_ids]
    if not ids:
        return {}

    sql = (
        "SELECT product_id, url FROM product_images "
        "WHERE tenant_id = %s AND position = %s AND product_id = ANY(%s::uuid[])"
    )
    try:
        await cur.execute(sql, (tenant_id, COVER_IMAGE_POSITION, ids))
        rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Loading product cover images")
    return {row["product_id"]: row["url"] for row in rows}


async def load_cover(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
) -> Optional[str]:
    """Return the stored cover value of one product, or ``None``."""
    sql = (
        "SELECT url FROM product_images "
        "WHERE tenant_id = %s AND product_id = %s::uuid AND position = %s"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id), COVER_IMAGE_POSITION))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Loading the product cover image")
    return row["url"] if row else None


async def upsert_cover(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
    url: str,
) -> Optional[dict[str, Any]]:
    """Write the cover row, replacing the URL of an existing one."""
    sql = (
        "INSERT INTO product_images (tenant_id, product_id, url, position) "
        "VALUES (%s, %s::uuid, %s, %s) "
        "ON CONFLICT (product_id, position) DO UPDATE "
        "SET url = EXCLUDED.url, updated_at = now() "
        "WHERE product_images.tenant_id = EXCLUDED.tenant_id "
        "RETURNING *"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id), url, COVER_IMAGE_POSITION))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Saving the product cover image")
    return dict(row) if row else None


async def delete_cover(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
) -> None:
    """Drop the cover row when an edit clears the image field."""
    sql = (
        "DELETE FROM product_images "
        "WHERE tenant_id = %s AND product_id = %s::uuid AND position = %s"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id), COVER_IMAGE_POSITION))
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Deleting the product cover image")

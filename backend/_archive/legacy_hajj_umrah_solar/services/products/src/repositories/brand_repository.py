"""Tenant-scoped CRUD for ``product_brands``.

Every statement filters on ``tenant_id``; the app connects as a BYPASSRLS role,
so that filter is the real isolation, exactly as in the other catalogue
repositories. Names are compared case-insensitively by the unique index
(``uq_product_brands_tenant_category_name``), so "Jinko Solar" and
"jinko solar" are the same brand to a tenant.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional
from uuid import UUID

from psycopg import AsyncCursor

from backend.libs.common.exceptions import DatabaseException
from backend.services.products.src.repositories.errors import raise_db_error
from backend.services.products.src.repositories.sql import ordered_params, placeholders

# ``category`` is not writable: a brand belongs to the tab it was created for.
_UPDATE_COLUMNS = frozenset({"name", "is_active", "updated_by"})


async def list_for_category(
    cur: AsyncCursor,
    tenant_id: str,
    category: str,
    include_inactive: bool = False,
) -> list[dict[str, Any]]:
    """Return one tab's brand names in case-insensitive alphabetical order.

    The order comes from the unique index's ``lower(name)`` component, so the
    form's dropdown needs no sort in Python.
    """
    where = "tenant_id = %s AND category = %s"
    if not include_inactive:
        where += " AND is_active"

    sql = (
        "SELECT id, category, name, is_active FROM product_brands "
        f"WHERE {where} ORDER BY lower(name)"
    )
    try:
        await cur.execute(sql, (tenant_id, category))
        rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Listing product brands")
    return [dict(row) for row in rows]


async def get(
    cur: AsyncCursor,
    tenant_id: str,
    brand_id: UUID | str,
) -> Optional[dict[str, Any]]:
    """Return one brand of this tenant, or ``None``."""
    sql = (
        "SELECT id, category, name, is_active FROM product_brands "
        "WHERE tenant_id = %s AND id = %s::uuid"
    )
    try:
        await cur.execute(sql, (tenant_id, str(brand_id)))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Loading the product brand")
    return dict(row) if row else None


async def insert(
    cur: AsyncCursor,
    tenant_id: str,
    category: str,
    name: str,
    actor_id: Optional[UUID | str] = None,
) -> dict[str, Any]:
    """Insert one brand name and return the stored row."""
    sql = (
        "INSERT INTO product_brands (tenant_id, category, name, created_by, updated_by) "
        f"VALUES ({placeholders(5)}) "
        "RETURNING id, category, name, is_active"
    )
    try:
        await cur.execute(sql, (tenant_id, category, name, actor_id, actor_id))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Creating the product brand")

    if row is None:
        raise DatabaseException("Creating the product brand returned no row")
    return dict(row)


async def update(
    cur: AsyncCursor,
    tenant_id: str,
    brand_id: UUID | str,
    values: Mapping[str, Any],
) -> Optional[dict[str, Any]]:
    """Patch one brand; ``None`` when the id is unknown to this tenant."""
    columns, params = ordered_params(values, _UPDATE_COLUMNS)
    if not columns:
        return await get(cur, tenant_id, brand_id)

    assignments = ", ".join(f"{column} = %s" for column in columns)
    sql = (
        f"UPDATE product_brands SET {assignments}, updated_at = now() "
        "WHERE tenant_id = %s AND id = %s::uuid "
        "RETURNING id, category, name, is_active"
    )
    bound = [*params, tenant_id, str(brand_id)]

    try:
        await cur.execute(sql, bound)
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Updating the product brand")
    return dict(row) if row else None


async def delete(cur: AsyncCursor, tenant_id: str, brand_id: UUID | str) -> bool:
    """Remove one brand from the tenant's list; ``False`` when it was unknown.

    Products keep their stored ``brand`` text, so deleting a name only takes it
    out of the pickers.
    """
    sql = "DELETE FROM product_brands WHERE tenant_id = %s AND id = %s::uuid RETURNING id"
    try:
        await cur.execute(sql, (tenant_id, str(brand_id)))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Deleting the product brand")
    return row is not None

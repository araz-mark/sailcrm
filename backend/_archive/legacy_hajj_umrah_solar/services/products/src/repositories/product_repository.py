"""Tenant-aware base CRUD for ``products``.

No category logic and no joins: the list view only ever reads this table, so a
page of one tab is a single count plus a single ordered select. Rows are
returned as plain dicts (the pool uses ``dict_row``); the service converts them
into domain value objects.

``tenant_id`` is not part of the update whitelist, and neither is ``category``:
a request can edit a product but never move it to another tenant or tab.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional
from uuid import UUID

from psycopg import AsyncCursor

from backend.libs.common.exceptions import DatabaseException, ValidationException
from backend.services.products.src.domain.constants import (
    DEFAULT_SORT_COLUMN,
    PRODUCT_SORT_COLUMNS,
)
from backend.services.products.src.domain.models import ProductQuery
from backend.services.products.src.repositories.errors import raise_db_error
from backend.services.products.src.repositories.sql import (
    like_pattern,
    ordered_params,
    placeholders,
)

# Columns the create path may write. Category-required scalars
# (rated_output_power_kw / inverter_type / phase_type, rated_power_w, the three
# battery columns, the three service columns) live here because the
# category-conditional CHECK on the base row needs them.
_INSERT_COLUMNS = frozenset(
    {
        "tenant_id",
        "category",
        "name",
        "sku",
        "brand",
        "spec",
        "description",
        "status",
        "stock",
        "unit_price",
        "buy_price",
        "rated_power_w",
        "rated_output_power_kw",
        "inverter_type",
        "phase_type",
        "battery_chemistry",
        "nominal_capacity_kwh",
        "nominal_voltage_v",
        "service_category",
        "service_subcategory",
        "pricing_type",
        "created_by",
        "updated_by",
    }
)

_UPDATE_COLUMNS = _INSERT_COLUMNS - {"tenant_id", "category", "created_by"}


async def insert(cur: AsyncCursor, values: Mapping[str, Any]) -> dict[str, Any]:
    """Insert one base row and return it as stored (defaults applied)."""
    columns, params = ordered_params(values, _INSERT_COLUMNS)
    if not columns:
        raise ValidationException("No product fields were supplied")

    sql = (
        f"INSERT INTO products ({', '.join(columns)}) "
        f"VALUES ({placeholders(len(columns))}) "
        "RETURNING *"
    )
    try:
        await cur.execute(sql, params)
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Creating the product")

    if row is None:
        raise DatabaseException("Creating the product returned no row")
    return dict(row)


async def update(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
    values: Mapping[str, Any],
) -> Optional[dict[str, Any]]:
    """Patch one base row; ``None`` when the id is unknown or soft-deleted."""
    columns, params = ordered_params(values, _UPDATE_COLUMNS)
    if not columns:
        return await get(cur, tenant_id, product_id)

    assignments = ", ".join(f"{column} = %s" for column in columns)
    sql = (
        f"UPDATE products SET {assignments}, updated_at = now() "
        "WHERE tenant_id = %s AND id = %s::uuid AND deleted_at IS NULL "
        "RETURNING *"
    )
    bound = [*params, tenant_id, str(product_id)]

    try:
        await cur.execute(sql, bound)
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Updating the product")
    return dict(row) if row else None


async def get(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
) -> Optional[dict[str, Any]]:
    """Return one live base row, or ``None`` when it was deleted."""
    sql = (
        "SELECT * FROM products "
        "WHERE tenant_id = %s AND id = %s::uuid AND deleted_at IS NULL"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id)))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Loading the product")
    return dict(row) if row else None


async def list_page(
    cur: AsyncCursor,
    query: ProductQuery,
) -> tuple[list[dict[str, Any]], int]:
    """Return one page of a category plus the total row count for the filter.

    ``status`` and ``brand`` are skipped when the filter bar sends its "all"
    sentinel (the router normalises it away), and the sort column comes from a
    whitelist so the ``ORDER BY`` can be interpolated safely.
    """
    where = ["tenant_id = %s", "category = %s", "deleted_at IS NULL"]
    params: list[Any] = [query.tenant_id, query.category]

    if query.status:
        where.append("status = %s")
        params.append(query.status)

    if query.brand:
        where.append("lower(brand) = lower(%s)")
        params.append(query.brand.strip())

    if query.search:
        term = query.search.strip()
        if term:
            pattern = like_pattern(term)
            where.append(
                "(name ILIKE %s OR sku ILIKE %s OR brand ILIKE %s OR spec ILIKE %s)"
            )
            params.extend([pattern] * 4)

    clause = " AND ".join(where)
    column = PRODUCT_SORT_COLUMNS.get(query.sort.strip().lower(), DEFAULT_SORT_COLUMN)
    direction = "DESC" if query.order.strip().lower() == "desc" else "ASC"
    offset = (query.page - 1) * query.page_size

    try:
        await cur.execute(f"SELECT count(*) AS total FROM products WHERE {clause}", params)
        count_row = await cur.fetchone()
        total = int(count_row["total"]) if count_row else 0

        await cur.execute(
            f"SELECT * FROM products WHERE {clause} "
            f"ORDER BY {column} {direction}, id {direction} "
            "LIMIT %s OFFSET %s",
            [*params, query.page_size, offset],
        )
        rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Listing products")

    return [dict(row) for row in rows], total


async def soft_delete(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
    actor_id: Optional[UUID | str] = None,
) -> Optional[dict[str, Any]]:
    """Stamp ``deleted_at`` so the SKU is free again for the same tab."""
    sql = (
        "UPDATE products SET deleted_at = now(), updated_at = now(), updated_by = %s "
        "WHERE tenant_id = %s AND id = %s::uuid AND deleted_at IS NULL "
        "RETURNING id"
    )
    try:
        await cur.execute(sql, (actor_id, tenant_id, str(product_id)))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Deleting the product")
    return dict(row) if row else None

"""1:1 detail access for the four ``product_*_specs`` tables.

The table name is always supplied by the category handler (never interpolated
from user input) and is checked against ``CATEGORY_DETAIL_TABLES`` before it
reaches the SQL. Every statement filters on ``tenant_id`` as well as
``product_id``; the app connects as a BYPASSRLS role, so that filter is the
real isolation.

Column names are the snake_case names from migration ``w8x9y0z1a2b3``. The
detail tables carry only ``product_id`` + the tenant/audit timestamps — there
are no ``created_by``/``updated_by`` columns to write.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional
from uuid import UUID

from psycopg import AsyncCursor

from backend.services.products.src.domain.constants import CATEGORY_DETAIL_TABLES
from backend.services.products.src.repositories.errors import raise_db_error
from backend.services.products.src.repositories.sql import ordered_params, placeholders

_DETAIL_TABLES = frozenset(CATEGORY_DETAIL_TABLES.values())


def _checked_table(table: str) -> str:
    """Return ``table`` only when it is one of the four known detail tables."""
    if table not in _DETAIL_TABLES:
        raise ValueError(f"Unknown product detail table: {table!r}")
    return table


async def load(
    cur: AsyncCursor,
    table: str,
    tenant_id: str,
    product_id: UUID | str,
) -> Optional[dict[str, Any]]:
    """Return the detail row for one product, or ``None`` when it has none."""
    sql = (
        f"SELECT * FROM {_checked_table(table)} "
        "WHERE tenant_id = %s AND product_id = %s::uuid"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id)))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context=f"Loading {table}")
    return dict(row) if row else None


async def load_many(
    cur: AsyncCursor,
    table: str,
    tenant_id: str,
    product_ids: Iterable[UUID | str],
) -> dict[UUID, dict[str, Any]]:
    """Return ``{product_id: row}`` for a page of products in one query."""
    ids = [str(product_id) for product_id in product_ids]
    if not ids:
        return {}

    sql = (
        f"SELECT * FROM {_checked_table(table)} "
        "WHERE tenant_id = %s AND product_id = ANY(%s::uuid[])"
    )
    try:
        await cur.execute(sql, (tenant_id, ids))
        rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context=f"Loading {table} rows")
    return {row["product_id"]: dict(row) for row in rows}


async def upsert(
    cur: AsyncCursor,
    table: str,
    tenant_id: str,
    product_id: UUID | str,
    values: Mapping[str, Any],
) -> Optional[dict[str, Any]]:
    """Insert or replace the detail row; skips the query for an empty block.

    The form hides the whole optional block behind a toggle, so a product may
    legitimately have no detail row at all. Returning ``None`` for empty
    ``values`` lets the service treat "cleared block" and "never filled in"
    identically.
    """
    if not values:
        return None

    resolved = _checked_table(table)
    columns, params = ordered_params(values)
    insert_columns = ["product_id", "tenant_id", *columns]
    assignments = ", ".join(f"{column} = EXCLUDED.{column}" for column in columns)

    sql = (
        f"INSERT INTO {resolved} ({', '.join(insert_columns)}) "
        f"VALUES ({placeholders(len(insert_columns))}) "
        f"ON CONFLICT (product_id) DO UPDATE SET {assignments}, updated_at = now() "
        f"WHERE {resolved}.tenant_id = EXCLUDED.tenant_id "
        "RETURNING *"
    )
    bound = [str(product_id), tenant_id, *params]

    try:
        await cur.execute(sql, bound)
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context=f"Saving {table}")
    return dict(row) if row else None


async def delete(
    cur: AsyncCursor,
    table: str,
    tenant_id: str,
    product_id: UUID | str,
) -> None:
    """Remove the detail row when an edit clears the optional block."""
    sql = (
        f"DELETE FROM {_checked_table(table)} "
        "WHERE tenant_id = %s AND product_id = %s::uuid"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id)))
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context=f"Deleting {table} row")

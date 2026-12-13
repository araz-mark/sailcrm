"""Tenant-aware SQL for the shop catalogue (the ``ecommerce_*`` tables).

A shop product is spread over nine tables, so this module is the only place
that knows the shape: the listing, its option axes, one row per variant,
the variant-to-value mapping, the gallery, and the stock triple
(location -> level -> movement).

Two rules hold for every statement here:

* ``tenant_id`` is bound on every table, including inside the CTE. The app
  connects as a BYPASSRLS role, so that predicate — not the policy — is the
  real isolation.
* Stock is never a column on the variant. ``variant_stock`` sums
  ``ecommerce_inventory_levels.available`` per product in one CTE, which is
  what the list sorts and filters on.

Rows come back as plain dicts (the pool uses ``dict_row``) and the service
turns them into frozen domain value objects.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional, Sequence
from uuid import UUID

from psycopg import AsyncCursor

from backend.libs.common.exceptions import DatabaseException, ValidationException
from backend.services.products.src.domain.constants import (
    DEFAULT_LOCATION_NAME,
    ECOMMERCE_MOVEMENT_REASON,
)
from backend.services.products.src.domain.models import EcommerceQuery
from backend.services.products.src.repositories.errors import raise_db_error
from backend.services.products.src.repositories.sql import (
    like_pattern,
    ordered_params,
    placeholders,
)

# Sort keys arrive as values, which the frontend casing transform leaves
# untouched (``transform.ts`` only rewrites keys) — accept both spellings.
_SORT_COLUMNS: dict[str, str] = {
    "title": "lower(p.title)",
    "price": "COALESCE(s.min_price, 0)",
    "inventory": "CASE WHEN p.track_inventory THEN COALESCE(s.quantity, 0) ELSE 0 END",
    "updatedat": "p.updated_at",
    "updated_at": "p.updated_at",
}
_DEFAULT_SORT_COLUMN = "lower(p.title)"

_STOCK_FILTERS: dict[str, str] = {
    "in": "(NOT p.track_inventory OR COALESCE(s.quantity, 0) > p.low_stock_threshold)",
    "low": (
        "(p.track_inventory AND COALESCE(s.quantity, 0) > 0 "
        "AND COALESCE(s.quantity, 0) <= p.low_stock_threshold)"
    ),
    "out": "(p.track_inventory AND COALESCE(s.quantity, 0) <= 0)",
}

_PRODUCT_INSERT_COLUMNS = frozenset(
    {
        "tenant_id",
        "title",
        "handle",
        "description",
        "vendor",
        "product_type",
        "collection",
        "tags",
        "channel",
        "status",
        "track_inventory",
        "low_stock_threshold",
        "requires_shipping",
        "weight_unit",
        "created_by",
        "updated_by",
    }
)

# ``tenant_id`` is absent on purpose: a request can edit a product but never
# move it to another tenant.
_PRODUCT_UPDATE_COLUMNS = _PRODUCT_INSERT_COLUMNS - {"tenant_id", "created_by"}

_VARIANT_INSERT_COLUMNS = frozenset(
    {
        "tenant_id",
        "product_id",
        "position",
        "sku",
        "barcode",
        "buy_price",
        "unit_price",
        "compare_at_price",
        "inventory_policy",
        "weight",
    }
)

_VARIANT_UPDATE_COLUMNS = _VARIANT_INSERT_COLUMNS - {"tenant_id", "product_id"}

# The per-product stock roll-up every list read joins to. Declared once so the
# count and the page select can never disagree about what "in stock" means.
_VARIANT_STOCK_CTE = """
    variant_stock AS (
        SELECT v.product_id,
               COALESCE(SUM(l.available), 0)::int AS quantity,
               MIN(v.unit_price) AS min_price
        FROM ecommerce_product_variants v
        LEFT JOIN ecommerce_inventory_levels l
               ON l.variant_id = v.id AND l.tenant_id = v.tenant_id
        WHERE v.tenant_id = %s
        GROUP BY v.product_id
    )
"""


def _ids(ids: Iterable[UUID | str]) -> list[str]:
    """psycopg binds a ``text[]``; cast it to ``uuid[]`` in the statement."""
    return [str(value) for value in ids]


# --- the listing -------------------------------------------------------------


async def get_product(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
) -> Optional[dict[str, Any]]:
    """Return one live shop product, or ``None`` when it was deleted."""
    sql = (
        "SELECT * FROM ecommerce_products "
        "WHERE tenant_id = %s AND id = %s::uuid AND deleted_at IS NULL"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id)))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Loading the shop product")
    return dict(row) if row else None


async def list_page(
    cur: AsyncCursor,
    query: EcommerceQuery,
) -> tuple[list[dict[str, Any]], int]:
    """Return one page of shop products plus the total row count.

    The stock filters are expressed against the ``variant_stock`` CTE so the
    table's "In stock / Low / Sold out" chips agree with the row tags, and the
    sort column comes from a whitelist so ``ORDER BY`` can be interpolated.
    """
    where = ["p.tenant_id = %s", "p.deleted_at IS NULL"]
    where_params: list[Any] = [query.tenant_id]

    if query.status:
        where.append("p.status = %s")
        where_params.append(query.status)

    if query.channel:
        where.append("p.channel = %s")
        where_params.append(query.channel)

    if query.stock and query.stock in _STOCK_FILTERS:
        where.append(_STOCK_FILTERS[query.stock])

    if query.search:
        term = query.search.strip()
        if term:
            pattern = like_pattern(term)
            where.append(
                "("
                "p.title ILIKE %s OR p.vendor ILIKE %s OR p.product_type ILIKE %s "
                "OR p.collection ILIKE %s OR p.handle ILIKE %s "
                "OR array_to_string(p.tags, ' ') ILIKE %s "
                "OR EXISTS ("
                "SELECT 1 FROM ecommerce_product_variants sv "
                "WHERE sv.tenant_id = p.tenant_id AND sv.product_id = p.id "
                "AND (sv.sku ILIKE %s OR sv.barcode ILIKE %s)"
                ")"
                ")"
            )
            where_params.extend([pattern] * 8)

    clause = " AND ".join(where)
    source = (
        f"WITH {_VARIANT_STOCK_CTE} "
        "SELECT {select} FROM ecommerce_products p "
        "LEFT JOIN variant_stock s ON s.product_id = p.id "
        f"WHERE {clause}"
    )
    column = _SORT_COLUMNS.get(query.sort.strip().lower(), _DEFAULT_SORT_COLUMN)
    direction = "DESC" if query.order.strip().lower() == "desc" else "ASC"
    offset = (query.page - 1) * query.page_size

    try:
        await cur.execute(
            source.format(select="count(*) AS total"),
            [query.tenant_id, *where_params],
        )
        count_row = await cur.fetchone()
        total = int(count_row["total"]) if count_row else 0

        await cur.execute(
            source.format(
                select=(
                    "p.*, COALESCE(s.quantity, 0)::int AS inventory_quantity, "
                    "s.min_price"
                )
            )
            + f" ORDER BY {column} {direction}, p.id {direction}"
            " LIMIT %s OFFSET %s",
            [query.tenant_id, *where_params, query.page_size, offset],
        )
        rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Listing the shop products")

    return [dict(row) for row in rows], total


async def insert_product(
    cur: AsyncCursor,
    values: Mapping[str, Any],
) -> dict[str, Any]:
    """Insert one product row and return it as stored (defaults applied)."""
    columns, params = ordered_params(values, _PRODUCT_INSERT_COLUMNS)
    if not columns:
        raise ValidationException("No shop product fields were supplied")

    sql = (
        f"INSERT INTO ecommerce_products ({', '.join(columns)}) "
        f"VALUES ({placeholders(len(columns))}) "
        "RETURNING *"
    )
    try:
        await cur.execute(sql, params)
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Creating the shop product")

    if row is None:
        raise DatabaseException("Creating the shop product returned no row")
    return dict(row)


async def update_product(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
    values: Mapping[str, Any],
) -> Optional[dict[str, Any]]:
    """Patch one product row; ``None`` when the id is unknown or deleted."""
    columns, params = ordered_params(values, _PRODUCT_UPDATE_COLUMNS)
    if not columns:
        return await get_product(cur, tenant_id, product_id)

    assignments = ", ".join(f"{column} = %s" for column in columns)
    sql = (
        f"UPDATE ecommerce_products SET {assignments}, updated_at = now() "
        "WHERE tenant_id = %s AND id = %s::uuid AND deleted_at IS NULL "
        "RETURNING *"
    )
    try:
        await cur.execute(sql, [*params, tenant_id, str(product_id)])
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Updating the shop product")
    return dict(row) if row else None


async def soft_delete_product(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
    actor_id: Optional[UUID | str] = None,
) -> Optional[dict[str, Any]]:
    """Stamp ``deleted_at`` so the handle is free again for the same tenant."""
    sql = (
        "UPDATE ecommerce_products SET deleted_at = now(), updated_at = now(), "
        "updated_by = %s "
        "WHERE tenant_id = %s AND id = %s::uuid AND deleted_at IS NULL "
        "RETURNING id"
    )
    try:
        await cur.execute(sql, (actor_id, tenant_id, str(product_id)))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Deleting the shop product")
    return dict(row) if row else None


async def delete_product_children(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
) -> None:
    """Drop the variant/option/media rows of a soft-deleted product.

    A soft-deleted row keeps its id forever, so the children have to go or the
    tenant could never reuse a SKU or a gallery object. The stock ledger
    cascades from the variants.
    """
    statements = (
        "DELETE FROM ecommerce_product_variants "
        "WHERE tenant_id = %s AND product_id = %s::uuid",
        "DELETE FROM ecommerce_product_options "
        "WHERE tenant_id = %s AND product_id = %s::uuid",
        "DELETE FROM ecommerce_product_media "
        "WHERE tenant_id = %s AND product_id = %s::uuid",
    )
    for sql in statements:
        try:
            await cur.execute(sql, (tenant_id, str(product_id)))
        except Exception as exc:  # noqa: BLE001 - translated below
            raise_db_error(exc, context="Deleting the shop product rows")


async def handle_in_use(
    cur: AsyncCursor,
    tenant_id: str,
    handle: str,
    exclude_id: Optional[UUID | str] = None,
) -> bool:
    """True when another live product already owns ``handle`` (case-insensitive)."""
    sql = (
        "SELECT 1 FROM ecommerce_products "
        "WHERE tenant_id = %s AND lower(handle) = lower(%s) "
        "AND deleted_at IS NULL "
        "AND (%s::uuid IS NULL OR id <> %s::uuid) "
        "LIMIT 1"
    )
    excluded = None if exclude_id is None else str(exclude_id)
    try:
        await cur.execute(sql, (tenant_id, handle, excluded, excluded))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Checking the shop product handle")
    return row is not None


# --- option axes -------------------------------------------------------------


async def load_options(
    cur: AsyncCursor,
    tenant_id: str,
    product_ids: Iterable[UUID | str],
) -> list[dict[str, Any]]:
    """Return every option value of a page, ordered by axis then by value."""
    ids = _ids(product_ids)
    if not ids:
        return []

    sql = (
        "SELECT o.product_id, o.id AS option_id, o.position AS option_position, "
        "o.name, val.id AS value_id, val.value "
        "FROM ecommerce_product_options o "
        "JOIN ecommerce_product_option_values val "
        "  ON val.option_id = o.id AND val.tenant_id = o.tenant_id "
        "WHERE o.tenant_id = %s AND o.product_id = ANY(%s::uuid[]) "
        "ORDER BY o.product_id, o.position, val.position"
    )
    try:
        await cur.execute(sql, (tenant_id, ids))
        rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Loading the shop product options")
    return [dict(row) for row in rows]


async def delete_options(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
) -> None:
    """Replace the axes wholesale; values and mappings cascade with them."""
    sql = (
        "DELETE FROM ecommerce_product_options "
        "WHERE tenant_id = %s AND product_id = %s::uuid"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id)))
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Replacing the shop product options")


async def insert_option(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
    position: int,
    name: str,
) -> UUID:
    """Insert one axis and return its id."""
    sql = (
        "INSERT INTO ecommerce_product_options (tenant_id, product_id, position, name) "
        "VALUES (%s, %s::uuid, %s, %s) "
        "RETURNING id"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id), position, name))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Creating a shop product option")

    if row is None:
        raise DatabaseException("Creating a shop product option returned no row")
    return row["id"]


async def insert_option_value(
    cur: AsyncCursor,
    tenant_id: str,
    option_id: UUID | str,
    position: int,
    value: str,
) -> UUID:
    """Insert one value of an axis and return its id."""
    sql = (
        "INSERT INTO ecommerce_product_option_values "
        "(tenant_id, option_id, position, value) "
        "VALUES (%s, %s::uuid, %s, %s) "
        "RETURNING id"
    )
    try:
        await cur.execute(sql, (tenant_id, str(option_id), position, value))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Creating a shop product option value")

    if row is None:
        raise DatabaseException("Creating a shop product option value returned no row")
    return row["id"]


# --- variants ----------------------------------------------------------------


async def load_variants(
    cur: AsyncCursor,
    tenant_id: str,
    product_ids: Iterable[UUID | str],
) -> list[dict[str, Any]]:
    """Return the variants of a page with their stock summed across locations."""
    ids = _ids(product_ids)
    if not ids:
        return []

    sql = (
        "SELECT v.id, v.product_id, v.position, v.sku, v.barcode, v.buy_price, "
        "v.unit_price, v.compare_at_price, v.inventory_policy, v.weight, "
        "COALESCE(SUM(l.available), 0)::int AS inventory_quantity "
        "FROM ecommerce_product_variants v "
        "LEFT JOIN ecommerce_inventory_levels l "
        "  ON l.variant_id = v.id AND l.tenant_id = v.tenant_id "
        "WHERE v.tenant_id = %s AND v.product_id = ANY(%s::uuid[]) "
        "GROUP BY v.id "
        "ORDER BY v.product_id, v.position"
    )
    try:
        await cur.execute(sql, (tenant_id, ids))
        rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Loading the shop product variants")
    return [dict(row) for row in rows]


async def load_variant_ids(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
) -> list[UUID]:
    """Return the ids of the variants a product currently has."""
    sql = (
        "SELECT id FROM ecommerce_product_variants "
        "WHERE tenant_id = %s AND product_id = %s::uuid"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id)))
        rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Loading the variant ids")
    return [row["id"] for row in rows]


async def delete_variants_except(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
    keep_ids: Sequence[UUID | str],
) -> None:
    """Drop the variants the edit removed, keeping the ones it echoed back."""
    sql = (
        "DELETE FROM ecommerce_product_variants "
        "WHERE tenant_id = %s AND product_id = %s::uuid"
    )
    params: list[Any] = [tenant_id, str(product_id)]
    if keep_ids:
        sql += " AND NOT (id = ANY(%s::uuid[]))"
        params.append(_ids(keep_ids))
    try:
        await cur.execute(sql, params)
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Deleting the removed variants")


async def shift_variant_positions(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
) -> None:
    """Move every position far out of the way before re-numbering.

    ``(product_id, position)`` is unique, so a variant that moves from 1 to 0
    would collide with the row still holding 0. Offsetting first makes the
    rewrite order-independent.
    """
    sql = (
        "UPDATE ecommerce_product_variants SET position = position + 1000 "
        "WHERE tenant_id = %s AND product_id = %s::uuid"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id)))
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Reordering the variants")


async def insert_variant(
    cur: AsyncCursor,
    values: Mapping[str, Any],
) -> UUID:
    """Insert one sellable row and return its id."""
    columns, params = ordered_params(values, _VARIANT_INSERT_COLUMNS)
    if not columns:
        raise ValidationException("No variant fields were supplied")

    sql = (
        f"INSERT INTO ecommerce_product_variants ({', '.join(columns)}) "
        f"VALUES ({placeholders(len(columns))}) "
        "RETURNING id"
    )
    try:
        await cur.execute(sql, params)
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Creating a variant")

    if row is None:
        raise DatabaseException("Creating a variant returned no row")
    return row["id"]


async def update_variant(
    cur: AsyncCursor,
    tenant_id: str,
    variant_id: UUID | str,
    values: Mapping[str, Any],
) -> None:
    """Patch one variant that the request echoed back with its id."""
    columns, params = ordered_params(values, _VARIANT_UPDATE_COLUMNS)
    if not columns:
        return

    assignments = ", ".join(f"{column} = %s" for column in columns)
    sql = (
        f"UPDATE ecommerce_product_variants SET {assignments}, updated_at = now() "
        "WHERE tenant_id = %s AND id = %s::uuid"
    )
    try:
        await cur.execute(sql, [*params, tenant_id, str(variant_id)])
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Updating a variant")


async def load_variant_option_values(
    cur: AsyncCursor,
    tenant_id: str,
    variant_ids: Iterable[UUID | str],
) -> list[dict[str, Any]]:
    """Return the value of each axis per variant, ordered by axis."""
    ids = _ids(variant_ids)
    if not ids:
        return []

    sql = (
        "SELECT m.variant_id, o.position AS option_position, val.value "
        "FROM ecommerce_variant_option_values m "
        "JOIN ecommerce_product_options o "
        "  ON o.id = m.option_id AND o.tenant_id = m.tenant_id "
        "JOIN ecommerce_product_option_values val "
        "  ON val.id = m.option_value_id AND val.tenant_id = m.tenant_id "
        "WHERE m.tenant_id = %s AND m.variant_id = ANY(%s::uuid[]) "
        "ORDER BY m.variant_id, o.position"
    )
    try:
        await cur.execute(sql, (tenant_id, ids))
        rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Loading the variant option values")
    return [dict(row) for row in rows]


async def insert_variant_option_value(
    cur: AsyncCursor,
    tenant_id: str,
    variant_id: UUID | str,
    option_id: UUID | str,
    option_value_id: UUID | str,
) -> None:
    """Map one variant onto one value of one axis."""
    sql = (
        "INSERT INTO ecommerce_variant_option_values "
        "(tenant_id, variant_id, option_id, option_value_id) "
        "VALUES (%s, %s::uuid, %s::uuid, %s::uuid)"
    )
    try:
        await cur.execute(
            sql,
            (tenant_id, str(variant_id), str(option_id), str(option_value_id)),
        )
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Mapping a variant to its option values")


# --- stock: locations, levels, ledger ---------------------------------------


async def default_location_id(cur: AsyncCursor, tenant_id: str) -> UUID:
    """Return the tenant's stock location, creating the seed one when needed.

    ``seed_default_ecommerce_location`` already runs at signup, so this is the
    repair path for a tenant that predates it. ``is_default`` is only claimed
    when no other location holds it, which keeps the partial unique index
    happy.
    """
    sql = (
        "INSERT INTO ecommerce_locations (tenant_id, name, is_default) "
        "VALUES (%s, %s, NOT EXISTS ("
        "SELECT 1 FROM ecommerce_locations WHERE tenant_id = %s AND is_default"
        ")) "
        "ON CONFLICT (tenant_id, lower(name)) DO UPDATE SET updated_at = now() "
        "RETURNING id"
    )
    try:
        await cur.execute(
            sql, (tenant_id, DEFAULT_LOCATION_NAME, tenant_id)
        )
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Resolving the stock location")

    if row is None:
        raise DatabaseException("Resolving the stock location returned no row")
    return row["id"]


async def variant_quantity(
    cur: AsyncCursor,
    tenant_id: str,
    variant_id: UUID | str,
) -> int:
    """Return the units available for one variant, summed across locations."""
    sql = (
        "SELECT COALESCE(SUM(available), 0)::int AS quantity "
        "FROM ecommerce_inventory_levels "
        "WHERE tenant_id = %s AND variant_id = %s::uuid"
    )
    try:
        await cur.execute(sql, (tenant_id, str(variant_id)))
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Reading the variant stock")
    return int(row["quantity"]) if row else 0


async def location_level(
    cur: AsyncCursor,
    tenant_id: str,
    variant_id: UUID | str,
    location_id: UUID | str,
) -> int:
    """Return the units held at one location for one variant."""
    sql = (
        "SELECT available FROM ecommerce_inventory_levels "
        "WHERE tenant_id = %s AND variant_id = %s::uuid AND location_id = %s::uuid"
    )
    try:
        await cur.execute(
            sql, (tenant_id, str(variant_id), str(location_id))
        )
        row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Reading the stock level")
    return int(row["available"]) if row else 0


async def set_level(
    cur: AsyncCursor,
    tenant_id: str,
    variant_id: UUID | str,
    location_id: UUID | str,
    available: int,
) -> None:
    """Store the units available at one location."""
    sql = (
        "INSERT INTO ecommerce_inventory_levels "
        "(tenant_id, variant_id, location_id, available) "
        "VALUES (%s, %s::uuid, %s::uuid, %s) "
        "ON CONFLICT (variant_id, location_id) DO UPDATE "
        "SET available = EXCLUDED.available, updated_at = now()"
    )
    try:
        await cur.execute(
            sql, (tenant_id, str(variant_id), str(location_id), available)
        )
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Writing the stock level")


async def insert_movement(
    cur: AsyncCursor,
    tenant_id: str,
    variant_id: UUID | str,
    location_id: UUID | str,
    delta: int,
    actor_id: Optional[UUID | str] = None,
    reason: str = ECOMMERCE_MOVEMENT_REASON,
    reference: Optional[str] = None,
    note: Optional[str] = None,
) -> None:
    """Append one signed change so the running total keeps its audit trail."""
    sql = (
        "INSERT INTO ecommerce_inventory_movements "
        "(tenant_id, variant_id, location_id, delta, reason, reference, note, created_by) "
        "VALUES (%s, %s::uuid, %s::uuid, %s, %s, %s, %s, %s)"
    )
    try:
        await cur.execute(
            sql,
            (
                tenant_id,
                str(variant_id),
                str(location_id),
                delta,
                reason,
                reference,
                note,
                actor_id,
            ),
        )
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Recording the stock movement")


# --- gallery -----------------------------------------------------------------


async def load_media(
    cur: AsyncCursor,
    tenant_id: str,
    product_ids: Iterable[UUID | str],
) -> list[dict[str, Any]]:
    """Return the gallery rows of a page, cover first."""
    ids = _ids(product_ids)
    if not ids:
        return []

    sql = (
        "SELECT product_id, url FROM ecommerce_product_media "
        "WHERE tenant_id = %s AND product_id = ANY(%s::uuid[]) "
        "ORDER BY product_id, position"
    )
    try:
        await cur.execute(sql, (tenant_id, ids))
        rows = await cur.fetchall()
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Loading the shop product images")
    return [dict(row) for row in rows]


async def replace_media(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
    urls: Sequence[str],
) -> None:
    """Rewrite the gallery, position 0 being the cover."""
    await delete_media(cur, tenant_id, product_id)
    if not urls:
        return

    sql = (
        "INSERT INTO ecommerce_product_media (tenant_id, product_id, url, position) "
        "VALUES (%s, %s::uuid, %s, %s)"
    )
    try:
        for position, url in enumerate(urls):
            await cur.execute(sql, (tenant_id, str(product_id), url, position))
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Saving the shop product images")


async def delete_media(
    cur: AsyncCursor,
    tenant_id: str,
    product_id: UUID | str,
) -> None:
    """Drop every gallery row of one product."""
    sql = (
        "DELETE FROM ecommerce_product_media "
        "WHERE tenant_id = %s AND product_id = %s::uuid"
    )
    try:
        await cur.execute(sql, (tenant_id, str(product_id)))
    except Exception as exc:  # noqa: BLE001 - translated below
        raise_db_error(exc, context="Clearing the shop product images")

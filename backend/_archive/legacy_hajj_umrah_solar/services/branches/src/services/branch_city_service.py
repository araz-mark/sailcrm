"""Persistence helpers for branch service-area cities."""

from __future__ import annotations

from typing import Any, List, Optional
from uuid import UUID, uuid4

from backend.libs.common.city_normalization import dedupe_city_names, normalize_city_name
from backend.libs.common.exceptions import BusinessLogicException, ErrorCode


async def fetch_service_cities(cur: Any, tenant_id: str, branch_id: UUID) -> List[str]:
    """Return display city names for a branch, sorted alphabetically."""
    await cur.execute(
        """
        SELECT city_name
        FROM branch_service_cities
        WHERE tenant_id = %s AND branch_id = %s
        ORDER BY city_name ASC
        """,
        (tenant_id, branch_id),
    )
    rows = await cur.fetchall()
    return [row["city_name"] for row in rows] if rows else []


async def fetch_service_cities_map(
    cur: Any,
    tenant_id: str,
    branch_ids: List[UUID],
) -> dict[UUID, List[str]]:
    """Batch-load service cities for multiple branches."""
    if not branch_ids:
        return {}
    placeholders = ", ".join(["%s"] * len(branch_ids))
    await cur.execute(
        f"""
        SELECT branch_id, city_name
        FROM branch_service_cities
        WHERE tenant_id = %s AND branch_id IN ({placeholders})
        ORDER BY city_name ASC
        """,
        (tenant_id, *branch_ids),
    )
    rows = await cur.fetchall()
    result: dict[UUID, List[str]] = {branch_id: [] for branch_id in branch_ids}
    for row in rows or []:
        result[row["branch_id"]].append(row["city_name"])
    return result


async def replace_service_cities(
    cur: Any,
    tenant_id: str,
    branch_id: UUID,
    cities: List[str],
) -> List[str]:
    """
    Replace all service cities for a branch.

    Raises BusinessLogicException when a city is already assigned to another branch.
    """
    normalized_cities = dedupe_city_names(cities)

    if normalized_cities:
        normalized_keys = [normalize_city_name(name) for name in normalized_cities]
        placeholders = ", ".join(["%s"] * len(normalized_keys))
        await cur.execute(
            f"""
            SELECT city_name, branch_id
            FROM branch_service_cities
            WHERE tenant_id = %s
              AND city_normalized IN ({placeholders})
              AND branch_id != %s
            LIMIT 1
            """,
            (tenant_id, *normalized_keys, branch_id),
        )
        conflict = await cur.fetchone()
        if conflict:
            raise BusinessLogicException(
                f"City '{conflict['city_name']}' is already assigned to another branch",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            )

    await cur.execute(
        """
        DELETE FROM branch_service_cities
        WHERE tenant_id = %s AND branch_id = %s
        """,
        (tenant_id, branch_id),
    )

    for display_name in normalized_cities:
        city_key = normalize_city_name(display_name)
        if city_key is None:
            continue
        await cur.execute(
            """
            INSERT INTO branch_service_cities (
                id, tenant_id, branch_id, city_name, city_normalized
            ) VALUES (%s, %s, %s, %s, %s)
            """,
            (uuid4(), tenant_id, branch_id, display_name, city_key),
        )

    return normalized_cities


async def tenant_has_multiple_branches(cur: Any, tenant_id: str) -> bool:
    """Return True when the tenant has more than one active branch."""
    await cur.execute(
        """
        SELECT id
        FROM branches
        WHERE tenant_id = %s AND status = 'active'
        """,
        (tenant_id,),
    )
    rows = await cur.fetchall()
    return len(rows) > 1


async def resolve_branch_for_city(
    cur: Any,
    tenant_id: str,
    city: Optional[str],
) -> Optional[UUID]:
    """
    Resolve a lead city to a branch.

    - Single active branch tenants always route to that branch.
    - Otherwise lookup ``branch_service_cities`` by normalized city name.
    """
    await cur.execute(
        """
        SELECT id
        FROM branches
        WHERE tenant_id = %s AND status = 'active'
        ORDER BY id ASC
        """,
        (tenant_id,),
    )
    active_branches = await cur.fetchall()
    if len(active_branches) == 1:
        return active_branches[0]["id"]

    city_key = normalize_city_name(city)
    if not city_key:
        return None

    await cur.execute(
        """
        SELECT bsc.branch_id
        FROM branch_service_cities bsc
        INNER JOIN branches b ON b.id = bsc.branch_id
        WHERE bsc.tenant_id = %s
          AND bsc.city_normalized = %s
          AND b.status = 'active'
        LIMIT 1
        """,
        (tenant_id, city_key),
    )
    row = await cur.fetchone()
    return row["branch_id"] if row else None

"""Business logic for tenant branch management."""

from datetime import datetime
from typing import Optional
from uuid import UUID, uuid4

from backend.libs.common.exceptions import (
    BusinessLogicException,
    DatabaseException,
    ErrorCode,
)
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.branches.src.api.schemas import (
    BranchResponse,
    CreateBranchRequest,
    ListBranchesResponse,
    PaginationMeta,
    UpdateBranchRequest,
)

from backend.services.branches.src.services.branch_city_service import (
    fetch_service_cities,
    fetch_service_cities_map,
    replace_service_cities,
)

logger = get_logger(__name__)


class BranchService:
    """CRUD operations for tenant branches."""

    def _row_to_response(self, row: dict, *, service_cities: Optional[list[str]] = None) -> BranchResponse:
        branch_uuid = row["id"]
        return BranchResponse(
            id=branch_uuid,
            branch_id=str(branch_uuid),
            tenant_id=row["tenant_id"],
            name=row["name"],
            city=row.get("city"),
            address=row.get("address"),
            status=row["status"],
            service_cities=service_cities if service_cities is not None else row.get("service_cities", []),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def create_branch(
        self,
        tenant_id: str,
        request: CreateBranchRequest,
    ) -> BranchResponse:
        """Create a branch for the tenant."""
        name = request.name.strip()
        if not name:
            raise BusinessLogicException(
                "Branch name is required",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT id FROM branches
                        WHERE tenant_id = %s AND lower(name) = lower(%s)
                        LIMIT 1
                        """,
                        (tenant_id, name),
                    )
                    if await cur.fetchone():
                        raise BusinessLogicException(
                            f"Branch '{name}' already exists for this tenant",
                            error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
                        )

                    branch_id = uuid4()
                    now = datetime.utcnow()
                    status = (request.status or "active").strip() or "active"

                    await cur.execute(
                        """
                        INSERT INTO branches (
                            id, tenant_id, name, city, address, status,
                            created_at, updated_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id, tenant_id, name, city, address, status,
                                  created_at, updated_at
                        """,
                        (
                            branch_id,
                            tenant_id,
                            name,
                            request.city.strip() if request.city else None,
                            request.address.strip() if request.address else None,
                            status,
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
                    if request.service_cities:
                        await replace_service_cities(
                            cur,
                            tenant_id,
                            branch_id,
                            request.service_cities,
                        )
                    service_cities = await fetch_service_cities(cur, tenant_id, branch_id)
                    await conn.commit()
                    return self._row_to_response(dict(row), service_cities=service_cities)
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Error creating branch: %s", exc, exc_info=True)
            raise DatabaseException(f"Failed to create branch: {exc}") from exc

    async def get_branch(self, tenant_id: str, branch_id: str) -> Optional[BranchResponse]:
        """Fetch one branch by ID."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT id, tenant_id, name, city, address, status,
                               created_at, updated_at
                        FROM branches
                        WHERE id = %s AND tenant_id = %s
                        LIMIT 1
                        """,
                        (branch_id, tenant_id),
                    )
                    row = await cur.fetchone()
                    if not row:
                        return None
                    service_cities = await fetch_service_cities(cur, tenant_id, UUID(branch_id))
                    return self._row_to_response(dict(row), service_cities=service_cities)
        except Exception as exc:
            logger.error("Error getting branch %s: %s", branch_id, exc, exc_info=True)
            raise DatabaseException(f"Failed to get branch: {exc}") from exc

    async def list_branches(
        self,
        tenant_id: str,
        page: int = 1,
        page_size: int = 50,
        search: Optional[str] = None,
        status: Optional[str] = None,
    ) -> ListBranchesResponse:
        """List branches with pagination."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    where = ["tenant_id = %s"]
                    params: list = [tenant_id]

                    if search:
                        where.append(
                            "(name ILIKE %s OR city ILIKE %s OR address ILIKE %s)"
                        )
                        term = f"%{search.strip()}%"
                        params.extend([term, term, term])

                    if status:
                        where.append("status = %s")
                        params.append(status)

                    where_clause = " AND ".join(where)

                    await cur.execute(
                        f"SELECT COUNT(*) AS count FROM branches WHERE {where_clause}",
                        params,
                    )
                    count_row = await cur.fetchone()
                    total_items = count_row["count"] if count_row else 0
                    total_pages = (
                        (total_items + page_size - 1) // page_size if total_items else 0
                    )
                    offset = (page - 1) * page_size

                    await cur.execute(
                        f"""
                        SELECT id, tenant_id, name, city, address, status,
                               created_at, updated_at
                        FROM branches
                        WHERE {where_clause}
                        ORDER BY name ASC
                        LIMIT %s OFFSET %s
                        """,
                        [*params, page_size, offset],
                    )
                    rows = await cur.fetchall()
                    branch_ids = [row["id"] for row in rows]
                    cities_map = await fetch_service_cities_map(cur, tenant_id, branch_ids)
                    items = [
                        self._row_to_response(
                            dict(row),
                            service_cities=cities_map.get(row["id"], []),
                        )
                        for row in rows
                    ]
                    return ListBranchesResponse(
                        items=items,
                        meta=PaginationMeta(
                            page=page,
                            page_size=page_size,
                            total_items=total_items,
                            total_pages=total_pages,
                            has_next=page < total_pages,
                            has_prev=page > 1,
                        ),
                    )
        except Exception as exc:
            logger.error("Error listing branches: %s", exc, exc_info=True)
            raise DatabaseException(f"Failed to list branches: {exc}") from exc

    async def update_branch(
        self,
        tenant_id: str,
        branch_id: str,
        request: UpdateBranchRequest,
    ) -> BranchResponse:
        """Update branch fields."""
        existing = await self.get_branch(tenant_id, branch_id)
        if existing is None:
            raise BusinessLogicException(
                f"Branch {branch_id} not found",
                error_code=ErrorCode.RESOURCE_NOT_FOUND,
            )

        update_fields = []
        params: list = []

        if request.name is not None:
            name = request.name.strip()
            if not name:
                raise BusinessLogicException(
                    "Branch name cannot be empty",
                    error_code=ErrorCode.VALIDATION_ERROR,
                )
            update_fields.append("name = %s")
            params.append(name)

        if request.city is not None:
            update_fields.append("city = %s")
            params.append(request.city.strip() or None)

        if request.address is not None:
            update_fields.append("address = %s")
            params.append(request.address.strip() or None)

        if request.status is not None:
            update_fields.append("status = %s")
            params.append(request.status.strip() or "active")

        if not update_fields and request.service_cities is None:
            return existing

        update_fields.append("updated_at = NOW()")
        params.extend([branch_id, tenant_id])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    if request.name is not None:
                        await cur.execute(
                            """
                            SELECT id FROM branches
                            WHERE tenant_id = %s
                              AND lower(name) = lower(%s)
                              AND id != %s
                            LIMIT 1
                            """,
                            (tenant_id, request.name.strip(), branch_id),
                        )
                        if await cur.fetchone():
                            raise BusinessLogicException(
                                f"Branch '{request.name}' already exists",
                                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
                            )

                    await cur.execute(
                        f"""
                        UPDATE branches
                        SET {', '.join(update_fields)}
                        WHERE id = %s AND tenant_id = %s
                        RETURNING id, tenant_id, name, city, address, status,
                                  created_at, updated_at
                        """,
                        params,
                    )
                    row = await cur.fetchone()
                    if request.service_cities is not None:
                        await replace_service_cities(
                            cur,
                            tenant_id,
                            UUID(branch_id),
                            request.service_cities,
                        )
                    service_cities = await fetch_service_cities(cur, tenant_id, UUID(branch_id))
                    await conn.commit()
                    return self._row_to_response(dict(row), service_cities=service_cities)
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Error updating branch %s: %s", branch_id, exc, exc_info=True)
            raise DatabaseException(f"Failed to update branch: {exc}") from exc

    async def delete_branch(self, tenant_id: str, branch_id: str) -> str:
        """Delete a branch when no users are assigned."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT id FROM branches
                        WHERE id = %s AND tenant_id = %s
                        LIMIT 1
                        """,
                        (branch_id, tenant_id),
                    )
                    if not await cur.fetchone():
                        raise BusinessLogicException(
                            f"Branch {branch_id} not found",
                            error_code=ErrorCode.RESOURCE_NOT_FOUND,
                        )

                    await cur.execute(
                        """
                        SELECT id FROM users
                        WHERE tenant_id = %s AND branch_id = %s
                        LIMIT 1
                        """,
                        (tenant_id, branch_id),
                    )
                    if await cur.fetchone():
                        raise BusinessLogicException(
                            "Cannot delete branch while users are assigned to it",
                            error_code=ErrorCode.BUSINESS_RULE_VIOLATION,
                        )

                    await cur.execute(
                        """
                        DELETE FROM branches
                        WHERE id = %s AND tenant_id = %s
                        """,
                        (branch_id, tenant_id),
                    )
                    await conn.commit()
                    return branch_id
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Error deleting branch %s: %s", branch_id, exc, exc_info=True)
            raise DatabaseException(f"Failed to delete branch: {exc}") from exc


_branch_service: Optional[BranchService] = None


def get_branch_service() -> BranchService:
    """Return branch service singleton."""
    global _branch_service
    if _branch_service is None:
        _branch_service = BranchService()
    return _branch_service

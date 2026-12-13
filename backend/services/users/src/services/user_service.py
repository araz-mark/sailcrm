"""User management service.

Accounts are created by an administrator with an explicit initial password;
there is no invitation email and no public signup. Writes commit here — routers
stay thin and never touch the database directly.
"""

import math
from typing import Any, Dict, Optional

from psycopg import errors as psycopg_errors

from backend.libs.common.exceptions import (
    BusinessLogicException,
    ErrorCode,
    ValidationException,
)
from backend.libs.common.logging import get_logger
from backend.libs.common.utils import DataValidator, SecurityUtils
from backend.libs.contracts.models.user import (
    USER_PUBLIC_COLUMNS,
    UserRole,
    UserStatus,
    serialize_user,
)
from backend.libs.db.connection import get_db_connection

logger = get_logger(__name__)

# A write that would leave the company without a usable administrator is
# rejected — there is no platform console to recover from it.
_LAST_ADMIN_MESSAGE = "The company must keep at least one active administrator"


class UserService:
    """CRUD for staff accounts."""

    async def _count_active_admins(self, conn: Any, exclude_user_id: Optional[str] = None) -> int:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT count(*) AS total
                FROM users
                WHERE role = %s AND status = %s AND id <> COALESCE(%s::uuid, '00000000-0000-0000-0000-000000000000'::uuid)
                """,
                (UserRole.ADMIN.value, UserStatus.ACTIVE.value, exclude_user_id),
            )
            row = await cur.fetchone()
        return int(row["total"]) if row else 0

    async def list_users(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        search: Optional[str] = None,
        role: Optional[UserRole] = None,
        status: Optional[UserStatus] = None,
    ) -> Dict[str, Any]:
        """Return a page of the staff roster."""
        where: list[str] = []
        values: list[Any] = []

        if search:
            where.append("(email ILIKE %s OR name ILIKE %s)")
            pattern = f"%{search.strip()}%"
            values.extend([pattern, pattern])
        if role is not None:
            where.append("role = %s")
            values.append(role.value)
        if status is not None:
            where.append("status = %s")
            values.append(status.value)

        where_sql = f"WHERE {' AND '.join(where)}" if where else ""

        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(f"SELECT count(*) AS total FROM users {where_sql}", tuple(values))
                total_row = await cur.fetchone()
                total = int(total_row["total"]) if total_row else 0

                await cur.execute(
                    f"""
                    SELECT {USER_PUBLIC_COLUMNS}
                    FROM users
                    {where_sql}
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple(values) + (page_size, (page - 1) * page_size),
                )
                rows = await cur.fetchall()

        total_pages = math.ceil(total / page_size) if page_size else 0
        return {
            "items": [serialize_user(row) for row in rows],
            "meta": {
                "page": page,
                "page_size": page_size,
                "total_items": total,
                "total_pages": total_pages,
                "has_next": page < total_pages,
                "has_prev": page > 1,
            },
        }

    async def create_user(
        self,
        *,
        email: str,
        password: str,
        name: Optional[str],
        role: UserRole,
    ) -> Dict[str, Any]:
        """Create a staff account with an administrator-chosen password."""
        email_validation = DataValidator.validate_email_address(email)
        if not email_validation.is_valid:
            raise ValidationException(
                f"Invalid email: {', '.join(email_validation.errors)}",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        strength = DataValidator.validate_password_strength(password)
        if not strength.is_valid:
            raise ValidationException(
                f"Weak password: {', '.join(strength.errors)}",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        INSERT INTO users (email, password_hash, name, role, status)
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING {USER_PUBLIC_COLUMNS}
                        """,
                        (
                            email.strip().lower(),
                            SecurityUtils.hash_password(password),
                            name.strip() if name else None,
                            role.value,
                            UserStatus.ACTIVE.value,
                        ),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except psycopg_errors.UniqueViolation:
            raise BusinessLogicException(
                "An account with that email already exists",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            )

        logger.info("User created: email=%s role=%s", row["email"], row["role"])
        return serialize_user(row)

    async def update_user(
        self,
        user_id: str,
        *,
        name: Optional[str] = None,
        email: Optional[str] = None,
        role: Optional[UserRole] = None,
        status: Optional[UserStatus] = None,
    ) -> Dict[str, Any]:
        """Edit an account's profile, role or status."""
        fields: list[str] = []
        values: list[Any] = []

        if name is not None:
            if not name.strip():
                raise ValidationException("Name cannot be empty")
            fields.append("name = %s")
            values.append(name.strip())

        if email is not None:
            email_validation = DataValidator.validate_email_address(email)
            if not email_validation.is_valid:
                raise ValidationException(
                    f"Invalid email: {', '.join(email_validation.errors)}",
                    error_code=ErrorCode.VALIDATION_ERROR,
                )
            fields.append("email = %s")
            values.append(email.strip().lower())

        if role is not None:
            fields.append("role = %s")
            values.append(role.value)

        if status is not None:
            fields.append("status = %s")
            values.append(status.value)

        if not fields:
            return await self.get_user(user_id)

        demoting = role is not None and role is not UserRole.ADMIN
        deactivating = status is not None and status is not UserStatus.ACTIVE

        try:
            async with get_db_connection() as conn:
                if demoting or deactivating:
                    if await self._count_active_admins(conn, exclude_user_id=user_id) == 0:
                        raise BusinessLogicException(
                            _LAST_ADMIN_MESSAGE,
                            error_code=ErrorCode.OPERATION_NOT_ALLOWED,
                        )

                async with conn.cursor() as cur:
                    await cur.execute(
                        f"UPDATE users SET {', '.join(fields)} WHERE id = %s RETURNING {USER_PUBLIC_COLUMNS}",
                        tuple(values) + (user_id,),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except psycopg_errors.UniqueViolation:
            raise BusinessLogicException(
                "An account with that email already exists",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            )

        if not row:
            raise BusinessLogicException("User not found", error_code=ErrorCode.RESOURCE_NOT_FOUND)

        logger.info("User updated: id=%s", user_id)
        return serialize_user(row)

    async def set_password(self, user_id: str, new_password: str) -> None:
        """Administrator override of a user's password."""
        strength = DataValidator.validate_password_strength(new_password)
        if not strength.is_valid:
            raise ValidationException(
                f"Weak password: {', '.join(strength.errors)}",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE users SET password_hash = %s WHERE id = %s",
                    (SecurityUtils.hash_password(new_password), user_id),
                )
                updated = cur.rowcount
            await conn.commit()

        if not updated:
            raise BusinessLogicException("User not found", error_code=ErrorCode.RESOURCE_NOT_FOUND)

        logger.info("Password set by administrator: id=%s", user_id)

    async def deactivate_user(self, user_id: str, *, actor_id: str) -> None:
        """Deactivate an account instead of deleting it (audit rows survive)."""
        if user_id == actor_id:
            raise BusinessLogicException(
                "You cannot deactivate your own account",
                error_code=ErrorCode.OPERATION_NOT_ALLOWED,
            )

        async with get_db_connection() as conn:
            if await self._count_active_admins(conn, exclude_user_id=user_id) == 0:
                raise BusinessLogicException(
                    _LAST_ADMIN_MESSAGE,
                    error_code=ErrorCode.OPERATION_NOT_ALLOWED,
                )

            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE users SET status = %s WHERE id = %s",
                    (UserStatus.INACTIVE.value, user_id),
                )
                updated = cur.rowcount
            await conn.commit()

        if not updated:
            raise BusinessLogicException("User not found", error_code=ErrorCode.RESOURCE_NOT_FOUND)

        logger.info("User deactivated: id=%s", user_id)

    async def get_user(self, user_id: str) -> Dict[str, Any]:
        """Return one account."""
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {USER_PUBLIC_COLUMNS} FROM users WHERE id = %s",
                    (user_id,),
                )
                row = await cur.fetchone()

        if not row:
            raise BusinessLogicException("User not found", error_code=ErrorCode.RESOURCE_NOT_FOUND)
        return serialize_user(row)


_user_service: Optional[UserService] = None


def get_user_service() -> UserService:
    """Return the process-wide user service."""
    global _user_service
    if _user_service is None:
        _user_service = UserService()
    return _user_service

"""Authentication and authorisation dependencies.

Single-company model: a token identifies one staff user and every guard reads
that user's role straight from the row. Tenants, branches, managers and lead
visibility no longer exist, so ``require_role`` is the entire authorisation
surface.
"""

from typing import Any, Callable, Dict

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.libs.auth.jwt_handler import decode_token
from backend.libs.common.exceptions import (
    AuthenticationException,
    AuthorizationException,
    ErrorCode,
)
from backend.libs.common.logging import get_logger
from backend.libs.contracts.models.user import UserRole, UserStatus
from backend.libs.db.connection import get_db_connection

logger = get_logger(__name__)

__all__ = [
    "UserRole",
    "UserStatus",
    "get_current_user",
    "require_role",
    "require_admin",
    "require_editor",
]

security = HTTPBearer()

_USER_COLUMNS = "id, email, name, role, status"


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> Dict[str, Any]:
    """Resolve the caller from the bearer token and load their account row."""
    payload = decode_token(credentials.credentials)
    if payload.get("type") != "access":
        raise AuthenticationException("A refresh token cannot be used to authenticate")

    user_id = str(payload.get("user_id") or "").strip()
    if not user_id:
        raise AuthenticationException("Token is missing the user id")

    async with get_db_connection(autocommit=True) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                f"SELECT {_USER_COLUMNS} FROM users WHERE id = %s",
                (user_id,),
            )
            row = await cur.fetchone()

    if not row:
        raise AuthenticationException("Account no longer exists")
    if str(row["status"]) != UserStatus.ACTIVE.value:
        raise AuthenticationException("Account is deactivated")

    return {
        "user_id": str(row["id"]),
        "email": row["email"],
        "name": row["name"],
        "role": str(row["role"]),
        "status": str(row["status"]),
    }


def require_role(*allowed_roles: UserRole) -> Callable[..., Any]:
    """Build a dependency that admits only the given roles.

    Usage::

        AdminOnly = require_role(UserRole.ADMIN)
        @router.post("", dependencies=[Depends(AdminOnly)])
    """
    allowed = {r.value if isinstance(r, UserRole) else str(r) for r in allowed_roles}

    async def _guard(
        current_user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        if current_user["role"] not in allowed:
            logger.warning(
                "Role denied: user=%s role=%s required=%s",
                current_user["user_id"],
                current_user["role"],
                sorted(allowed),
            )
            raise AuthorizationException(
                "You do not have permission to perform this action",
                error_code=ErrorCode.INSUFFICIENT_PERMISSIONS,
            )
        return current_user

    return _guard


require_admin = require_role(UserRole.ADMIN)
require_editor = require_role(UserRole.ADMIN, UserRole.EDITOR)

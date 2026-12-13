"""Authentication service for the SIAL Accountants API.

Single company, no public signup, no email delivery:

* an administrator creates accounts and sets the first password
  (see ``services/users``);
* staff sign in here and may change their own password;
* deactivated accounts cannot authenticate.

Transaction boundaries live in this service — every write commits before the
method returns.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from psycopg import errors as psycopg_errors

from backend.libs.auth.jwt_handler import create_token_pair, decode_token
from backend.libs.common.exceptions import (
    AuthenticationException,
    BusinessLogicException,
    ErrorCode,
    ValidationException,
)
from backend.libs.common.logging import get_logger
from backend.libs.common.utils import DataValidator, SecurityUtils
from backend.libs.contracts.models.user import (
    USER_PUBLIC_COLUMNS,
    UserStatus,
    serialize_user,
)
from backend.libs.db.connection import get_db_connection
from backend.libs.security.account_lockout import get_account_lockout_manager

logger = get_logger(__name__)


def _minutes_until(moment: datetime) -> int:
    """Whole minutes left until ``moment``; naive values are read as UTC."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(1, int((moment - datetime.now(timezone.utc)).total_seconds() / 60))


class AuthService:
    """Sign-in, token refresh and self-service password change."""

    async def _load_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {USER_PUBLIC_COLUMNS} FROM users WHERE id = %s",
                    (user_id,),
                )
                return await cur.fetchone()

    async def login_user(self, email: str, password: str) -> Dict[str, Any]:
        """Authenticate a staff user; return tokens plus the public profile."""
        email_validation = DataValidator.validate_email_address(email)
        if not email_validation.is_valid:
            raise ValidationException(
                f"Invalid email: {', '.join(email_validation.errors)}",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        email = email.strip().lower()

        lockout = get_account_lockout_manager()
        is_locked, lockout_until = await lockout.check_lockout(email)
        if is_locked and lockout_until is not None:
            logger.warning("Login blocked: locked account email=%s", email)
            raise AuthenticationException(
                "Account is temporarily locked after repeated failed attempts. "
                f"Try again in {_minutes_until(lockout_until)} minutes."
            )

        # One connection: read the credential row, then stamp ``last_login`` only
        # when the password and status both check out. The rejection is raised
        # after the block so a wrong password never travels through the pool's
        # exception path, where it would be logged as a database failure.
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {USER_PUBLIC_COLUMNS}, password_hash FROM users WHERE email = %s",
                    (email,),
                )
                row = await cur.fetchone()
                password_ok = bool(row) and SecurityUtils.verify_password(
                    password, row["password_hash"]
                )
                authenticated_row: Optional[Dict[str, Any]] = None
                if password_ok and str(row["status"]) == UserStatus.ACTIVE.value:
                    await cur.execute(
                        f"UPDATE users SET last_login = %s WHERE id = %s "
                        f"RETURNING {USER_PUBLIC_COLUMNS}",
                        (datetime.now(timezone.utc), row["id"]),
                    )
                    authenticated_row = await cur.fetchone()
            if authenticated_row is not None:
                await conn.commit()

        if not password_ok:
            await lockout.record_failed_attempt(email)
            raise AuthenticationException("Invalid email or password")

        if authenticated_row is None:
            raise AuthenticationException("Account is deactivated. Contact an administrator.")

        await lockout.record_successful_attempt(email)

        tokens = create_token_pair(
            {
                "user_id": str(authenticated_row["id"]),
                "email": authenticated_row["email"],
                "role": str(authenticated_row["role"]),
            }
        )
        logger.info(
            "Login succeeded: user=%s role=%s",
            authenticated_row["id"],
            authenticated_row["role"],
        )
        return {"tokens": tokens, "user": serialize_user(authenticated_row)}

    async def refresh_tokens(self, refresh_token: str) -> Dict[str, Any]:
        """Issue a new token pair from a refresh token still backed by an active account."""
        payload = decode_token(refresh_token)
        if payload.get("type") != "refresh":
            raise AuthenticationException("Only refresh tokens can be exchanged")

        user_id = str(payload.get("user_id") or "").strip()
        if not user_id:
            raise AuthenticationException("Token is missing the user id")

        row = await self._load_user(user_id)
        if not row:
            raise AuthenticationException("Account no longer exists")
        if str(row["status"]) != UserStatus.ACTIVE.value:
            raise AuthenticationException("Account is deactivated")

        tokens = create_token_pair(
            {
                "user_id": str(row["id"]),
                "email": row["email"],
                "role": str(row["role"]),
            }
        )
        # The profile rides along so the browser can restore a session from the
        # refresh cookie alone, without an extra ``GET /auth/me`` hop.
        return {"tokens": tokens, "user": serialize_user(row)}

    async def get_user(self, user_id: str) -> Dict[str, Any]:
        """Return the public profile of one account."""
        row = await self._load_user(user_id)
        if not row:
            raise BusinessLogicException("User not found", error_code=ErrorCode.RESOURCE_NOT_FOUND)
        return serialize_user(row)

    async def update_profile(
        self,
        user_id: str,
        *,
        name: Optional[str] = None,
        email: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update the caller's own name/email."""
        fields: list[str] = []
        values: list[Any] = []

        if name is not None:
            name = name.strip()
            if not name:
                raise ValidationException("Name cannot be empty")
            fields.append("name = %s")
            values.append(name)

        if email is not None:
            email_validation = DataValidator.validate_email_address(email)
            if not email_validation.is_valid:
                raise ValidationException(
                    f"Invalid email: {', '.join(email_validation.errors)}",
                    error_code=ErrorCode.VALIDATION_ERROR,
                )
            fields.append("email = %s")
            values.append(email.strip().lower())

        if not fields:
            return await self.get_user(user_id)

        values.append(user_id)
        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"UPDATE users SET {', '.join(fields)} WHERE id = %s RETURNING {USER_PUBLIC_COLUMNS}",
                        tuple(values),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except psycopg_errors.UniqueViolation:
            raise BusinessLogicException(
                "That email address is already in use",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            )

        if not row:
            raise BusinessLogicException("User not found", error_code=ErrorCode.RESOURCE_NOT_FOUND)

        logger.info("Profile updated: user=%s", user_id)
        return serialize_user(row)

    async def change_password(
        self, user_id: str, current_password: str, new_password: str
    ) -> None:
        """Change the caller's own password after re-checking the current one."""
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT email, password_hash FROM users WHERE id = %s",
                    (user_id,),
                )
                row = await cur.fetchone()

        if not row:
            raise BusinessLogicException("User not found", error_code=ErrorCode.RESOURCE_NOT_FOUND)
        if not SecurityUtils.verify_password(current_password, row["password_hash"]):
            raise AuthenticationException("Current password is incorrect")
        if current_password == new_password:
            raise ValidationException("The new password must differ from the current one")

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
            await conn.commit()

        # A successful password change clears any failed-login counter.
        await get_account_lockout_manager().record_successful_attempt(str(row["email"]))
        logger.info("Password changed: user=%s", user_id)


_auth_service: Optional[AuthService] = None


def get_auth_service() -> AuthService:
    """Return the process-wide auth service."""
    global _auth_service
    if _auth_service is None:
        _auth_service = AuthService()
    return _auth_service

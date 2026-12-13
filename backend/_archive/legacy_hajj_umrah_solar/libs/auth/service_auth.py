"""
Internal service-to-service authentication for multi-tenant SaaS platform.

Each service that needs to call another service issues a short-lived JWT signed
by AUTH_INTERNAL_SERVICE_SECRET — a secret that is completely separate from:
  - AUTH_JWT_SECRET_KEY  (user-facing tokens)
  - DB_JWT_TOKEN / DB_SERVICE_KEY  (Supabase database access only)

Token shape
-----------
{
  "iss":   "internal-service-auth",
  "sub":   "<caller service name>",   e.g. "whatsapp"
  "aud":   "<target service name>",   e.g. "commercebot"
  "scope": "<space-separated scopes>",e.g. "commercebot:invoke"
  "type":  "service",
  "iat":   <unix timestamp>,
  "exp":   <unix timestamp>           short TTL, default 5 minutes
}

Usage (caller side)
-------------------
    from backend.libs.auth.service_auth import create_service_token
    token = create_service_token(caller="whatsapp", target="commercebot", scopes=["commercebot:invoke"])
    headers = {"Authorization": f"Bearer {token}"}

Usage (callee side — FastAPI dependency)
----------------------------------------
    from backend.libs.auth.service_auth import require_service_token

    @router.post("/conversations/reply")
    async def reply(
        payload: ...,
        caller: dict = Depends(require_service_token("commercebot:invoke")),
    ):
        ...

Combined user-or-service dependency
------------------------------------
    from backend.libs.auth.service_auth import get_current_user_or_service

    @router.post("/conversations/reply")
    async def reply(
        payload: ...,
        caller: dict = Depends(get_current_user_or_service("commercebot:invoke")),
    ):
        ...
"""

import jwt
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional

from fastapi import Depends, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import AuthenticationException, AuthorizationException, ErrorCode
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

_SERVICE_BEARER = HTTPBearer()

# Fixed token metadata
_ISSUER = "internal-service-auth"
_TOKEN_TYPE = "service"
_ALGORITHM = "HS256"
_DEFAULT_TTL_SECONDS = 300  # 5 minutes


def _get_service_secret() -> str:
    """Return the dedicated internal-service signing secret."""
    secret = get_config().auth.internal_service_secret
    if not secret:
        raise RuntimeError(
            "AUTH_INTERNAL_SERVICE_SECRET is not configured. "
            "Set it in your environment / GitHub Secrets."
        )
    return secret


# ---------------------------------------------------------------------------
# Token creation
# ---------------------------------------------------------------------------

def create_service_token(
    *,
    caller: str,
    target: str,
    scopes: List[str],
    ttl_seconds: int = _DEFAULT_TTL_SECONDS,
) -> str:
    """
    Issue a short-lived service JWT for an internal service call.

    Args:
        caller: Name of the service issuing this token (e.g. "whatsapp").
        target: Name of the destination service (e.g. "commercebot").
        scopes: List of operation scopes this token grants (e.g. ["commercebot:invoke"]).
        ttl_seconds: Token lifetime in seconds (default 300 = 5 min).

    Returns:
        Encoded JWT string.
    """
    now = datetime.now(timezone.utc)
    payload = {
        "iss": _ISSUER,
        "sub": caller,
        "aud": target,
        "scope": " ".join(scopes),
        "type": _TOKEN_TYPE,
        "iat": now,
        "exp": now + timedelta(seconds=ttl_seconds),
    }
    token = jwt.encode(payload, _get_service_secret(), algorithm=_ALGORITHM)
    logger.debug("service_auth.issued caller=%s target=%s scopes=%s", caller, target, scopes)
    return token


# ---------------------------------------------------------------------------
# Token verification
# ---------------------------------------------------------------------------

def verify_service_token(token: str, *, expected_target: Optional[str] = None) -> Dict[str, Any]:
    """
    Decode and validate an internal service JWT.

    Args:
        token: Raw JWT string.
        expected_target: If set, the token's ``aud`` claim must match this value.

    Returns:
        Decoded payload dict with at minimum: sub, aud, scope, type.

    Raises:
        AuthenticationException: Token is invalid, expired, or not a service token.
    """
    try:
        options: Dict[str, Any] = {
            "require": ["iss", "sub", "aud", "exp", "iat"],
            "verify_aud": bool(expected_target),
        }
        decode_kwargs: Dict[str, Any] = {
            "algorithms": [_ALGORITHM],
            "issuer": _ISSUER,
            "options": options,
        }
        if expected_target:
            decode_kwargs["audience"] = expected_target
        payload = jwt.decode(token, _get_service_secret(), **decode_kwargs)
    except jwt.ExpiredSignatureError:
        logger.warning("service_auth.expired")
        raise AuthenticationException("Service token has expired", error_code=ErrorCode.TOKEN_EXPIRED)
    except jwt.InvalidTokenError as exc:
        logger.warning("service_auth.invalid err=%s", exc)
        raise AuthenticationException(f"Invalid service token", error_code=ErrorCode.TOKEN_INVALID)

    if payload.get("type") != _TOKEN_TYPE:
        raise AuthenticationException(
            "Token is not a service token",
            error_code=ErrorCode.TOKEN_INVALID,
        )

    return payload


def _get_token_scopes(payload: Dict[str, Any]) -> List[str]:
    """Return list of scope strings from token payload."""
    scope_str = payload.get("scope", "")
    return [s.strip() for s in scope_str.split() if s.strip()]


# ---------------------------------------------------------------------------
# FastAPI dependencies
# ---------------------------------------------------------------------------

def require_service_token(*required_scopes: str):
    """
    FastAPI dependency factory — protects an endpoint so that only an
    internal service with the right scopes may call it.

    Usage:
        caller: dict = Depends(require_service_token("commercebot:invoke"))

    Returns dict with keys: sub (caller service name), aud, scope (list).
    """
    async def _dependency(
        credentials: HTTPAuthorizationCredentials = Depends(_SERVICE_BEARER),
    ) -> Dict[str, Any]:
        token = credentials.credentials
        payload = verify_service_token(token)

        if required_scopes:
            granted = set(_get_token_scopes(payload))
            missing = set(required_scopes) - granted
            if missing:
                logger.warning(
                    "service_auth.scope_denied caller=%s missing=%s",
                    payload.get("sub"),
                    missing,
                )
                raise AuthorizationException(
                    f"Service token missing required scopes: {sorted(missing)}",
                    required_permission="service_scope",
                    error_code=ErrorCode.INSUFFICIENT_PERMISSIONS,
                )

        logger.debug(
            "service_auth.verified caller=%s scopes=%s",
            payload.get("sub"),
            _get_token_scopes(payload),
        )
        return {
            "caller_service": payload["sub"],
            "target_service": payload.get("aud"),
            "scopes": _get_token_scopes(payload),
            "token_type": _TOKEN_TYPE,
        }

    return _dependency


def get_current_user_or_service(*service_scopes: str):
    """
    FastAPI dependency factory — accepts either:
      - A valid user JWT  (returns the standard user dict from get_current_user)
      - A valid internal service JWT with the required scopes

    This lets endpoints serve both interactive tenant users and internal service
    calls without dual route definitions.

    The returned dict always contains a ``token_type`` key:
      - ``"access"``  for user tokens
      - ``"service"`` for service tokens

    Usage:
        caller: dict = Depends(get_current_user_or_service("commercebot:invoke"))
    """
    from backend.libs.auth.permissions import get_current_user  # local import avoids circular

    async def _dependency(request: Request) -> Dict[str, Any]:
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.lower().startswith("bearer "):
            raise AuthenticationException(
                "Authorization header missing",
                error_code=ErrorCode.AUTHENTICATION_FAILED,
            )

        raw_token = auth_header[7:].strip()

        # Peek at the token type before full decode to decide which path to take.
        # We attempt a decode-without-verification just to read the 'type' claim.
        try:
            unverified = jwt.decode(raw_token, options={"verify_signature": False})
        except Exception:
            raise AuthenticationException("Malformed token", error_code=ErrorCode.TOKEN_INVALID)

        if unverified.get("type") == _TOKEN_TYPE:
            # --- Service token path ---
            payload = verify_service_token(raw_token)
            if service_scopes:
                granted = set(_get_token_scopes(payload))
                missing = set(service_scopes) - granted
                if missing:
                    raise AuthorizationException(
                        f"Service token missing required scopes: {sorted(missing)}",
                        required_permission="service_scope",
                        error_code=ErrorCode.INSUFFICIENT_PERMISSIONS,
                    )
            return {
                "caller_service": payload["sub"],
                "target_service": payload.get("aud"),
                "scopes": _get_token_scopes(payload),
                "token_type": _TOKEN_TYPE,
                # Expose tenant_id as None — routes using this dependency must read
                # tenant_id from the request payload, not from the caller context.
                "tenant_id": None,
            }
        else:
            # --- User token path ---
            from fastapi.security import HTTPAuthorizationCredentials
            from fastapi import Request as FastAPIRequest
            creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=raw_token)
            return await get_current_user(request=request, credentials=creds)

    return _dependency

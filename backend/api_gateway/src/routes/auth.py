"""Authentication routes: sign-in, refresh, profile and password change.

There is no public signup — an administrator creates accounts through
``/api/v1/users``. There are no email flows either: an administrator sets a
password when needed, and a signed-in user changes their own here.
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request, Response
from fastapi import status as http_status
from pydantic import BaseModel, EmailStr, Field

from backend.api_gateway.src.services.auth_service import get_auth_service
from backend.libs.auth.permissions import get_current_user
from backend.libs.common.config import get_config
from backend.libs.common.exceptions import AuthenticationException
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["Auth"], redirect_slashes=False)

# Refresh token lives in an httpOnly cookie so the static frontend never has to
# persist it in localStorage.
REFRESH_COOKIE_NAME = "sial_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"


class LoginRequest(BaseModel):
    """Credentials for the sign-in endpoint."""

    email: EmailStr = Field(..., description="Account email")
    password: str = Field(..., min_length=1, max_length=128, description="Account password")


class RefreshRequest(BaseModel):
    """Optional body for cookie-less clients."""

    refresh_token: Optional[str] = Field(None, description="Refresh token, when not using cookies")


class ProfileUpdateRequest(BaseModel):
    """Fields a user may change on their own profile."""

    name: Optional[str] = Field(None, min_length=1, max_length=150)
    email: Optional[EmailStr] = None


class ChangePasswordRequest(BaseModel):
    """Self-service password change."""

    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


def _refresh_cookie_secure() -> bool:
    """Mark the cookie Secure outside local development."""
    return not get_config().is_development()


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=get_config().auth.jwt_refresh_token_expire_days * 24 * 60 * 60,
        httponly=True,
        secure=_refresh_cookie_secure(),
        samesite="lax",
        path=REFRESH_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=_refresh_cookie_secure(),
        samesite="lax",
    )


@router.post("/login", summary="Sign in")
async def login(payload: LoginRequest, response: Response) -> Dict[str, Any]:
    """Authenticate with email and password."""
    result = await get_auth_service().login_user(payload.email, payload.password)
    tokens = result["tokens"]
    _set_refresh_cookie(response, tokens["refresh_token"])
    return {
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "token_type": tokens.get("token_type", "bearer"),
        "user": result["user"],
    }


@router.post("/refresh", summary="Exchange a refresh token for a new pair")
async def refresh(
    request: Request,
    response: Response,
    payload: Optional[RefreshRequest] = None,
) -> Dict[str, Any]:
    """Rotate tokens using the refresh cookie (or a body token for API clients)."""
    token = (payload.refresh_token if payload else None) or request.cookies.get(
        REFRESH_COOKIE_NAME
    )
    if not token:
        raise AuthenticationException("Refresh token is missing")

    result = await get_auth_service().refresh_tokens(token)
    tokens = result["tokens"]
    _set_refresh_cookie(response, tokens["refresh_token"])
    return {
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "token_type": tokens.get("token_type", "bearer"),
        "user": result["user"],
    }


@router.post("/logout", summary="Sign out")
async def logout(
    response: Response,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, str]:
    """Clear the refresh cookie. Access tokens expire on their own."""
    _clear_refresh_cookie(response)
    logger.info("Logout: user=%s", current_user["user_id"])
    return {"message": "Signed out"}


@router.get("/me", summary="Current user profile")
async def get_me(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Return the signed-in user's profile."""
    return await get_auth_service().get_user(current_user["user_id"])


@router.patch("/me", summary="Update own profile")
async def update_me(
    payload: ProfileUpdateRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Change the signed-in user's name or email."""
    return await get_auth_service().update_profile(
        current_user["user_id"], name=payload.name, email=payload.email
    )


@router.post(
    "/change-password",
    status_code=http_status.HTTP_204_NO_CONTENT,
    summary="Change own password",
)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> None:
    """Change the signed-in user's password after re-checking the current one."""
    await get_auth_service().change_password(
        current_user["user_id"], payload.current_password, payload.new_password
    )

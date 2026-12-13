"""User management routes.

Thin by design: guards live here, business rules live in the service, and typed
domain exceptions bubble up to the handlers registered by the API gateway.
"""

from typing import Any, Dict, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi import status as http_status

from backend.libs.auth.permissions import UserRole, require_admin, require_role
from backend.libs.common.logging import get_logger
from backend.libs.contracts.models.user import UserStatus
from backend.services.users.src.api.schemas import (
    CreateUserRequest,
    DeleteUserResponse,
    ListUsersResponse,
    SetPasswordRequest,
    UpdateUserRequest,
    UserResponse,
)
from backend.services.users.src.services.user_service import get_user_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/users", tags=["Users"], redirect_slashes=False)

# Editors see the roster (assignment pickers in the CMS need it); only admins
# may write.
_ROSTER_READERS = require_role(UserRole.ADMIN, UserRole.EDITOR)


@router.get("", response_model=ListUsersResponse, summary="List staff accounts")
async def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: Optional[str] = Query(None, max_length=100, description="Match email or name"),
    role: Optional[UserRole] = Query(None),
    status: Optional[UserStatus] = Query(None),
    _: Dict[str, Any] = Depends(_ROSTER_READERS),
) -> ListUsersResponse:
    """Return a page of the staff roster."""
    result = await get_user_service().list_users(
        page=page, page_size=page_size, search=search, role=role, status=status
    )
    return ListUsersResponse(**result)


@router.post(
    "",
    response_model=UserResponse,
    status_code=http_status.HTTP_201_CREATED,
    summary="Create staff account",
)
async def create_user(
    payload: CreateUserRequest,
    _: Dict[str, Any] = Depends(require_admin),
) -> UserResponse:
    """Create an account with an administrator-chosen password."""
    created = await get_user_service().create_user(
        email=payload.email,
        password=payload.password,
        name=payload.name,
        role=payload.role,
    )
    return UserResponse(**created)


@router.get("/{user_id}", response_model=UserResponse, summary="Get one staff account")
async def get_user(
    user_id: UUID,
    _: Dict[str, Any] = Depends(_ROSTER_READERS),
) -> UserResponse:
    """Return a single account by id."""
    return UserResponse(**await get_user_service().get_user(str(user_id)))


@router.patch("/{user_id}", response_model=UserResponse, summary="Update staff account")
async def update_user(
    user_id: UUID,
    payload: UpdateUserRequest,
    _: Dict[str, Any] = Depends(require_admin),
) -> UserResponse:
    """Change an account's profile, role or status."""
    updated = await get_user_service().update_user(
        str(user_id),
        name=payload.name,
        email=payload.email,
        role=payload.role,
        status=payload.status,
    )
    return UserResponse(**updated)


@router.post(
    "/{user_id}/password",
    status_code=http_status.HTTP_204_NO_CONTENT,
    summary="Set a user's password",
)
async def set_password(
    user_id: UUID,
    payload: SetPasswordRequest,
    _: Dict[str, Any] = Depends(require_admin),
) -> None:
    """Administrator override of a user's password (the no-email recovery path)."""
    await get_user_service().set_password(str(user_id), payload.new_password)


@router.delete("/{user_id}", response_model=DeleteUserResponse, summary="Deactivate a staff account")
async def deactivate_user(
    user_id: UUID,
    current_user: Dict[str, Any] = Depends(require_admin),
) -> DeleteUserResponse:
    """Deactivate rather than delete, so audit rows keep their author."""
    await get_user_service().deactivate_user(
        str(user_id), actor_id=current_user["user_id"]
    )
    return DeleteUserResponse(message="Account deactivated", user_id=str(user_id))

"""User management schemas.

Accounts are created by an administrator and the password is set at creation
time — there is no invitation email and no public signup.
"""

from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from backend.libs.contracts.models.user import UserRole, UserStatus


class CreateUserRequest(BaseModel):
    """Admin payload for a new staff account."""

    email: EmailStr = Field(..., description="Login email")
    password: str = Field(..., min_length=8, max_length=128, description="Initial password")
    name: Optional[str] = Field(None, max_length=150, description="Display name")
    role: UserRole = Field(UserRole.VIEWER, description="admin | editor | viewer")


class UpdateUserRequest(BaseModel):
    """Admin payload for editing an existing account."""

    name: Optional[str] = Field(None, min_length=1, max_length=150)
    email: Optional[EmailStr] = None
    role: Optional[UserRole] = None
    status: Optional[UserStatus] = None


class SetPasswordRequest(BaseModel):
    """Admin payload for overriding a user's password."""

    new_password: str = Field(..., min_length=8, max_length=128)


class UserResponse(BaseModel):
    """A staff account without its password hash."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(..., description="User id")
    email: EmailStr = Field(..., description="Login email")
    name: Optional[str] = Field(None, description="Display name")
    role: str = Field(..., description="admin | editor | viewer")
    status: str = Field(..., description="active | inactive")
    last_login: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class PaginationMeta(BaseModel):
    """Page metadata for the roster."""

    page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_prev: bool


class ListUsersResponse(BaseModel):
    """Paginated roster."""

    items: List[UserResponse]
    meta: PaginationMeta


class DeleteUserResponse(BaseModel):
    """Result of deactivating an account."""

    message: str
    user_id: str

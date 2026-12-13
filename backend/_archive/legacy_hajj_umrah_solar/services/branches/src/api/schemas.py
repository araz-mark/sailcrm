"""Pydantic schemas for branch management API."""

from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from backend.libs.common.city_normalization import dedupe_city_names


class CreateBranchRequest(BaseModel):
    """Request body for creating a branch."""

    name: str = Field(..., min_length=1, max_length=255, description="Branch display name")
    city: Optional[str] = Field(None, max_length=100, description="City or locality")
    address: Optional[str] = Field(None, max_length=255, description="Street address")
    status: Optional[str] = Field(default="active", description="Branch status")
    service_cities: List[str] = Field(
        default_factory=list,
        description="Cities whose leads route to this branch",
    )

    @field_validator("service_cities", mode="before")
    @classmethod
    def normalize_service_cities(cls, value: object) -> List[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            return []
        return dedupe_city_names([str(item) for item in value])

    class Config:
        json_schema_extra = {
            "example": {
                "name": "Lahore Main",
                "city": "Lahore",
                "address": "123 Mall Road",
                "status": "active",
            }
        }


class UpdateBranchRequest(BaseModel):
    """Request body for updating a branch."""

    name: Optional[str] = Field(None, min_length=1, max_length=255)
    city: Optional[str] = Field(None, max_length=100)
    address: Optional[str] = Field(None, max_length=255)
    status: Optional[str] = Field(None, description="Branch status")
    service_cities: Optional[List[str]] = Field(
        None,
        description="Replace service-area cities when provided",
    )

    @field_validator("service_cities", mode="before")
    @classmethod
    def normalize_service_cities(cls, value: object) -> Optional[List[str]]:
        if value is None:
            return None
        if not isinstance(value, list):
            return []
        return dedupe_city_names([str(item) for item in value])


class BranchResponse(BaseModel):
    """Branch record returned from the API."""

    id: UUID = Field(..., description="Branch UUID")
    branch_id: str = Field(..., description="Branch ID as string")
    tenant_id: str = Field(..., description="Tenant identifier")
    name: str = Field(..., description="Branch name")
    city: Optional[str] = Field(None, description="City")
    address: Optional[str] = Field(None, description="Address")
    status: str = Field(..., description="Branch status")
    service_cities: List[str] = Field(
        default_factory=list,
        description="Cities whose leads route to this branch",
    )
    created_at: datetime = Field(..., description="Created timestamp")
    updated_at: datetime = Field(..., description="Updated timestamp")

    class Config:
        from_attributes = True


class PaginationMeta(BaseModel):
    """Pagination metadata."""

    page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_prev: bool


class ListBranchesResponse(BaseModel):
    """Paginated branch list."""

    items: List[BranchResponse]
    meta: PaginationMeta


class DeleteBranchResponse(BaseModel):
    """Branch deletion confirmation."""

    message: str
    branch_id: str

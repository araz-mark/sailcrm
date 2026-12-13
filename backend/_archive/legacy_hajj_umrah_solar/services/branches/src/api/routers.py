"""Branch management API routes."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.libs.auth.permissions import UserRole, get_current_user, require_role
from backend.libs.common.exceptions import BusinessLogicException, ErrorCode
from backend.libs.common.logging import get_logger
from backend.services.branches.src.api.schemas import (
    BranchResponse,
    CreateBranchRequest,
    DeleteBranchResponse,
    ListBranchesResponse,
    UpdateBranchRequest,
)
from backend.services.branches.src.services.branch_service import get_branch_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/branches", tags=["Branches"], redirect_slashes=False)

_ADMIN = require_role(UserRole.ADMIN, UserRole.SUPERADMIN)


@router.post(
    "",
    response_model=BranchResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create branch",
    description="Create a new branch for the current tenant.",
)
async def create_branch(
    request: CreateBranchRequest,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_ADMIN),
) -> BranchResponse:
    """Create a tenant branch."""
    try:
        result = await get_branch_service().create_branch(
            tenant_id=current_user["tenant_id"],
            request=request,
        )
        logger.info(
            "Branch created: %s (tenant=%s, by=%s)",
            result.name,
            current_user["tenant_id"],
            current_user["user_id"],
        )
        return result
    except BusinessLogicException as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=exc.to_dict(),
        ) from exc
    except Exception as exc:
        logger.error("Error creating branch: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to create branch",
            },
        ) from exc


@router.get(
    "",
    response_model=ListBranchesResponse,
    summary="List branches",
    description="List branches for the current tenant.",
)
@router.get(
    "/",
    response_model=ListBranchesResponse,
    include_in_schema=False,
)
async def list_branches(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_ADMIN),
) -> ListBranchesResponse:
    """List tenant branches."""
    try:
        return await get_branch_service().list_branches(
            tenant_id=current_user["tenant_id"],
            page=page,
            page_size=page_size,
            search=search,
            status=status,
        )
    except Exception as exc:
        logger.error("Error listing branches: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to list branches",
            },
        ) from exc


@router.get(
    "/{branch_id}",
    response_model=BranchResponse,
    summary="Get branch",
    description="Get a branch by ID.",
)
async def get_branch(
    branch_id: str,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_ADMIN),
) -> BranchResponse:
    """Fetch one branch."""
    branch = await get_branch_service().get_branch(
        tenant_id=current_user["tenant_id"],
        branch_id=branch_id,
    )
    if branch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": "Branch not found",
                "error_code": ErrorCode.RESOURCE_NOT_FOUND.value,
            },
        )
    return branch


@router.put(
    "/{branch_id}",
    response_model=BranchResponse,
    summary="Update branch",
    description="Update branch details.",
)
async def update_branch(
    branch_id: str,
    request: UpdateBranchRequest,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_ADMIN),
) -> BranchResponse:
    """Update a branch."""
    try:
        return await get_branch_service().update_branch(
            tenant_id=current_user["tenant_id"],
            branch_id=branch_id,
            request=request,
        )
    except BusinessLogicException as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if exc.error_code == ErrorCode.RESOURCE_NOT_FOUND
            else status.HTTP_409_CONFLICT
        )
        raise HTTPException(status_code=code, detail=exc.to_dict()) from exc
    except Exception as exc:
        logger.error("Error updating branch %s: %s", branch_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to update branch",
            },
        ) from exc


@router.delete(
    "/{branch_id}",
    response_model=DeleteBranchResponse,
    summary="Delete branch",
    description="Delete a branch when no users are assigned.",
)
async def delete_branch(
    branch_id: str,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_ADMIN),
) -> DeleteBranchResponse:
    """Delete a branch."""
    try:
        deleted_id = await get_branch_service().delete_branch(
            tenant_id=current_user["tenant_id"],
            branch_id=branch_id,
        )
        return DeleteBranchResponse(
            message="Branch deleted successfully",
            branch_id=deleted_id,
        )
    except BusinessLogicException as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=exc.to_dict(),
        ) from exc
    except Exception as exc:
        logger.error("Error deleting branch %s: %s", branch_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to delete branch",
            },
        ) from exc

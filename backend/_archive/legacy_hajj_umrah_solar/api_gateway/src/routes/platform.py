"""
Platform (Super Admin) console routes.

Everything under ``/api/v1/platform`` is restricted to ``UserRole.SUPERADMIN``.
The console replaces public self-service signup: it provisions tenants, verifies
their administrator email and manages subscription dates and lifecycle status.
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.api_gateway.src.services.platform_service import get_platform_service
from backend.libs.auth.permissions import require_role, UserRole
from backend.libs.contracts.schemas.base import (
    PlatformActionResponse,
    PlatformOverviewResponse,
    PlatformTenantCreateRequest,
    PlatformTenantItem,
    PlatformTenantListResponse,
    PlatformTenantUpdateRequest,
)
from backend.libs.common.exceptions import (
    BusinessLogicException,
    ErrorCode,
    ValidationException,
)
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/platform", tags=["Platform Admin"])

# Every endpoint in this module is SuperAdmin only.
require_superadmin = require_role(UserRole.SUPERADMIN)


def _error_response(exc: Exception) -> HTTPException:
    """Translate service exceptions into HTTP responses."""
    if isinstance(exc, ValidationException):
        logger.warning("Platform validation error: %s", str(exc))
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=exc.to_dict(),
        )

    if isinstance(exc, BusinessLogicException):
        logger.warning("Platform business error: %s", str(exc))
        error_code = getattr(exc.error_code, "value", None)
        http_status = (
            status.HTTP_404_NOT_FOUND
            if error_code == ErrorCode.RESOURCE_NOT_FOUND.value
            else status.HTTP_409_CONFLICT
        )
        return HTTPException(status_code=http_status, detail=exc.to_dict())

    logger.error("Unexpected platform error: %s", str(exc), exc_info=True)
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail={
            "error": "Internal server error",
            "error_code": ErrorCode.INTERNAL_ERROR.value,
            "message": "The platform request could not be completed",
        },
    )


@router.get(
    "/overview",
    response_model=PlatformOverviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Platform KPI overview",
    description="Aggregate tenant counts used by the SuperAdmin dashboard.",
)
async def get_overview(_admin: Dict[str, Any] = Depends(require_superadmin)):
    try:
        return await get_platform_service().overview()
    except Exception as e:
        raise _error_response(e)


@router.get(
    "/tenants",
    response_model=PlatformTenantListResponse,
    status_code=status.HTTP_200_OK,
    summary="List tenants",
    description="Paginated tenant directory with subscription and administrator details.",
)
async def list_tenants(
    search: Optional[str] = Query(None, max_length=255, description="Match name, id or admin email"),
    status_filter: Optional[str] = Query(
        None,
        alias="status",
        description="Tenant status: active, expired, suspended, cancelled, pending",
    ),
    plan: Optional[str] = Query(None, description="Subscription plan: trial or premium"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _admin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        return await get_platform_service().list_tenants(
            search=search,
            status=status_filter,
            plan=plan,
            page=page,
            page_size=page_size,
        )
    except Exception as e:
        raise _error_response(e)


@router.post(
    "/tenants",
    status_code=status.HTTP_201_CREATED,
    summary="Create tenant",
    description=(
        "Provision a tenant, its subscription and its primary administrator. "
        "The administrator must be verified before they can sign in."
    ),
)
async def create_tenant(
    request: PlatformTenantCreateRequest,
    admin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        return await get_platform_service().create_tenant(
            organization_name=request.organization_name,
            full_name=request.full_name,
            email=request.email,
            password=request.password,
            phone=request.phone,
            plan=request.plan,
            billing_cycle=request.billing_cycle,
            expires_at=request.expires_at,
            trial_ends_at=request.trial_ends_at,
            send_verification_email=request.send_verification_email,
            actor=admin,
        )
    except Exception as e:
        raise _error_response(e)


@router.get(
    "/tenants/{tenant_id}",
    response_model=PlatformTenantItem,
    status_code=status.HTTP_200_OK,
    summary="Get tenant",
    description="Full account details for a single tenant.",
)
async def get_tenant(
    tenant_id: str,
    _admin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        return await get_platform_service().get_tenant(tenant_id)
    except Exception as e:
        raise _error_response(e)


@router.patch(
    "/tenants/{tenant_id}",
    response_model=PlatformTenantItem,
    status_code=status.HTTP_200_OK,
    summary="Update tenant",
    description=(
        "Update tenant profile fields, lifecycle status and subscription plan, "
        "billing cycle, expiry and trial dates."
    ),
)
async def update_tenant(
    tenant_id: str,
    request: PlatformTenantUpdateRequest,
    admin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        return await get_platform_service().update_tenant(
            tenant_id,
            name=request.name,
            contact_email=request.contact_email,
            contact_phone=request.contact_phone,
            contact_address=request.contact_address,
            status=request.status,
            plan=request.plan,
            billing_cycle=request.billing_cycle,
            expires_at=request.expires_at,
            trial_ends_at=request.trial_ends_at,
            auto_renew=request.auto_renew,
            clear_dates=request.clear_dates,
            actor=admin,
        )
    except Exception as e:
        raise _error_response(e)


@router.post(
    "/tenants/{tenant_id}/verify-email",
    response_model=PlatformActionResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify tenant administrator email",
    description="Marks the primary administrator email as verified so they can sign in.",
)
async def verify_tenant_admin(
    tenant_id: str,
    admin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        return await get_platform_service().verify_primary_admin(tenant_id)
    except Exception as e:
        raise _error_response(e)


@router.post(
    "/tenants/{tenant_id}/resend-verification",
    response_model=PlatformActionResponse,
    status_code=status.HTTP_200_OK,
    summary="Resend verification email",
    description="Sends a fresh verification link to the tenant administrator.",
)
async def resend_tenant_verification(
    tenant_id: str,
    admin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        return await get_platform_service().resend_verification(tenant_id)
    except Exception as e:
        raise _error_response(e)

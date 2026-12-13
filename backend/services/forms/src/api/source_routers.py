"""Lead source routes — the catalogue of where enquiries come from.

Thin by design: guards live here, rules live in ``SourceService``, and typed
domain exceptions bubble up to the handlers registered by the API gateway.

Every staff role may read the list because the lead form builds its Source
picker from it; only an administrator changes the catalogue itself, mirroring
the Stages tab beside it in Settings.
"""

from typing import Any, Dict
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi import status as http_status

from backend.libs.auth.permissions import UserRole, require_admin, require_role
from backend.libs.common.logging import get_logger
from backend.services.forms.src.api.schemas import (
    CreateLeadSourceRequest,
    LeadSourceResponse,
    ListLeadSourcesResponse,
    ReorderLeadSourcesRequest,
    UpdateLeadSourceRequest,
)
from backend.services.forms.src.services.source_service import get_source_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/lead-sources", tags=["Lead sources"], redirect_slashes=False)

_SOURCE_READERS = require_role(UserRole.ADMIN, UserRole.EDITOR, UserRole.VIEWER)


@router.get(
    "",
    response_model=ListLeadSourcesResponse,
    summary="List lead sources",
)
async def list_sources(
    _: Dict[str, Any] = Depends(_SOURCE_READERS),
) -> ListLeadSourcesResponse:
    """Every source in display order, inactive ones included."""
    return ListLeadSourcesResponse(**await get_source_service().list_sources())


@router.post(
    "",
    response_model=LeadSourceResponse,
    status_code=http_status.HTTP_201_CREATED,
    summary="Add a lead source",
)
async def create_source(
    payload: CreateLeadSourceRequest,
    _: Dict[str, Any] = Depends(require_admin),
) -> LeadSourceResponse:
    """Append a source to the catalogue, or insert it at ``position``."""
    created = await get_source_service().create_source(
        name=payload.name, position=payload.position
    )
    return LeadSourceResponse(**created)


@router.put(
    "/order",
    response_model=ListLeadSourcesResponse,
    summary="Reorder the catalogue",
)
async def reorder_sources(
    payload: ReorderLeadSourcesRequest,
    _: Dict[str, Any] = Depends(require_admin),
) -> ListLeadSourcesResponse:
    """Rewrite every position from the order the Settings tab sends."""
    return ListLeadSourcesResponse(
        **await get_source_service().reorder_sources(
            [str(source_id) for source_id in payload.ids]
        )
    )


@router.patch(
    "/{source_id}",
    response_model=LeadSourceResponse,
    summary="Update a lead source",
)
async def update_source(
    source_id: UUID,
    payload: UpdateLeadSourceRequest,
    _: Dict[str, Any] = Depends(require_admin),
) -> LeadSourceResponse:
    """Rename, reorder or deactivate a source; its slug never changes."""
    updated = await get_source_service().update_source(
        str(source_id),
        name=payload.name,
        position=payload.position,
        is_active=payload.is_active,
    )
    return LeadSourceResponse(**updated)


@router.delete(
    "/{source_id}",
    status_code=http_status.HTTP_204_NO_CONTENT,
    summary="Delete a lead source",
)
async def delete_source(
    source_id: UUID,
    _: Dict[str, Any] = Depends(require_admin),
) -> None:
    """Delete a source that no lead currently points at."""
    await get_source_service().delete_source(str(source_id))

"""Lead stage routes — the ordered vocabulary of the pipeline.

Thin by design: guards live here, rules live in ``StageService``, and typed
domain exceptions bubble up to the handlers registered by the API gateway.

Every staff role may read the list because the lead form builds its Stage
picker from it; only an administrator changes the pipeline itself, mirroring
the Users tab beside it in Settings.
"""

from typing import Any, Dict
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi import status as http_status

from backend.libs.auth.permissions import UserRole, require_admin, require_role
from backend.libs.common.logging import get_logger
from backend.services.forms.src.api.schemas import (
    CreateLeadStageRequest,
    LeadStageResponse,
    ListLeadStagesResponse,
    ReorderLeadStagesRequest,
    UpdateLeadStageRequest,
)
from backend.services.forms.src.services.stage_service import get_stage_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/lead-stages", tags=["Lead stages"], redirect_slashes=False)

_STAGE_READERS = require_role(UserRole.ADMIN, UserRole.EDITOR, UserRole.VIEWER)


@router.get(
    "",
    response_model=ListLeadStagesResponse,
    summary="List lead stages",
)
async def list_stages(
    _: Dict[str, Any] = Depends(_STAGE_READERS),
) -> ListLeadStagesResponse:
    """Every stage in pipeline order, inactive ones included."""
    return ListLeadStagesResponse(**await get_stage_service().list_stages())


@router.post(
    "",
    response_model=LeadStageResponse,
    status_code=http_status.HTTP_201_CREATED,
    summary="Add a lead stage",
)
async def create_stage(
    payload: CreateLeadStageRequest,
    _: Dict[str, Any] = Depends(require_admin),
) -> LeadStageResponse:
    """Append a stage to the pipeline, or insert it at ``position``."""
    created = await get_stage_service().create_stage(
        name=payload.name, position=payload.position
    )
    return LeadStageResponse(**created)


@router.put(
    "/order",
    response_model=ListLeadStagesResponse,
    summary="Reorder the pipeline",
)
async def reorder_stages(
    payload: ReorderLeadStagesRequest,
    _: Dict[str, Any] = Depends(require_admin),
) -> ListLeadStagesResponse:
    """Rewrite every position from the order the Settings tab sends."""
    return ListLeadStagesResponse(
        **await get_stage_service().reorder_stages([str(stage_id) for stage_id in payload.ids])
    )


@router.patch(
    "/{stage_id}",
    response_model=LeadStageResponse,
    summary="Update a lead stage",
)
async def update_stage(
    stage_id: UUID,
    payload: UpdateLeadStageRequest,
    _: Dict[str, Any] = Depends(require_admin),
) -> LeadStageResponse:
    """Rename, reorder or deactivate a stage; its slug never changes."""
    updated = await get_stage_service().update_stage(
        str(stage_id),
        name=payload.name,
        position=payload.position,
        is_active=payload.is_active,
    )
    return LeadStageResponse(**updated)


@router.delete(
    "/{stage_id}",
    status_code=http_status.HTTP_204_NO_CONTENT,
    summary="Delete a lead stage",
)
async def delete_stage(
    stage_id: UUID,
    _: Dict[str, Any] = Depends(require_admin),
) -> None:
    """Delete a custom stage that no lead currently sits in."""
    await get_stage_service().delete_stage(str(stage_id))

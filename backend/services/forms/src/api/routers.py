"""Back-office routes for website enquiries.

Thin by design: guards live here, business rules live in the service, and typed
domain exceptions bubble up to the handlers registered by the API gateway.

Readers see every form submission and its lead; only administrators and
editors may move a lead through the pipeline, because that is the record of
who was contacted and when. Deleting a lead is administrator-only.
"""

from datetime import datetime
from typing import Any, Dict, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi import status as http_status

from backend.libs.auth.permissions import UserRole, require_admin, require_role
from backend.libs.common.logging import get_logger
from backend.services.forms.src.api.schemas import (
    LeadResponse,
    ListSubmissionsResponse,
    SubmissionDetail,
    UpdateLeadRequest,
)
from backend.services.forms.src.services.submission_service import (
    get_submission_service,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/forms", tags=["Forms"], redirect_slashes=False)

# Every staff role may read enquiries (analysts and the viewer account included);
# changing pipeline state is an editor/admin action.
_FORM_READERS = require_role(UserRole.ADMIN, UserRole.EDITOR, UserRole.VIEWER)
_FORM_EDITORS = require_role(UserRole.ADMIN, UserRole.EDITOR)


@router.get(
    "/submissions",
    response_model=ListSubmissionsResponse,
    summary="List form submissions",
)
async def list_submissions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    form_key: Optional[str] = Query(None, max_length=40, description="free_consultation | enquiry_card | contact_enquiry"),
    stage: Optional[str] = Query(
        None, max_length=60, description="Stage slug, e.g. `contacted` (see /lead-stages)"
    ),
    source_page: Optional[str] = Query(None, max_length=255, description="Exact page path, e.g. /services/gp-partners/"),
    search: Optional[str] = Query(None, max_length=100, description="Match name, email, practice or phone"),
    created_from: Optional[datetime] = Query(None, description="Inclusive lower bound on created_at"),
    created_to: Optional[datetime] = Query(None, description="Inclusive upper bound on created_at"),
    include_spam: bool = Query(False, description="Spam-labelled leads are hidden unless requested"),
    _: Dict[str, Any] = Depends(_FORM_READERS),
) -> ListSubmissionsResponse:
    """Newest first, optionally narrowed by form, stage, page or search term."""
    result = await get_submission_service().list_submissions(
        page=page,
        page_size=page_size,
        form_key=form_key,
        stage=stage,
        source_page=source_page,
        search=search,
        created_from=created_from,
        created_to=created_to,
        include_spam=include_spam,
    )
    return ListSubmissionsResponse(**result)


@router.get(
    "/submissions/{submission_id}",
    response_model=SubmissionDetail,
    summary="Get one form submission",
)
async def get_submission(
    submission_id: UUID,
    _: Dict[str, Any] = Depends(_FORM_READERS),
) -> SubmissionDetail:
    """Everything the enquirer sent, plus the posted body and bot signals."""
    return SubmissionDetail(
        **await get_submission_service().get_submission(str(submission_id))
    )


@router.get(
    "/leads/{lead_id}",
    response_model=LeadResponse,
    summary="Get one lead",
)
async def get_lead(
    lead_id: UUID,
    _: Dict[str, Any] = Depends(_FORM_READERS),
) -> LeadResponse:
    """Return the pipeline state for one submission."""
    return LeadResponse(**await get_submission_service().get_lead(str(lead_id)))


@router.patch(
    "/leads/{lead_id}",
    response_model=LeadResponse,
    summary="Update a lead",
)
async def update_lead(
    lead_id: UUID,
    payload: UpdateLeadRequest,
    current_user: Dict[str, Any] = Depends(_FORM_EDITORS),
) -> LeadResponse:
    """Edit a lead: pipeline state, the lead's own fields and the enquiry.

    Sending a nullable field as ``null`` clears it; omitting the field leaves
    it alone. ``exclude_unset`` is what preserves that distinction — the
    service defaults every keyword it does not receive to its own ``UNSET``
    sentinel. Milestones are stamped by the service, so they never appear in
    the request.
    """
    changes = payload.model_dump(exclude_unset=True)
    updated = await get_submission_service().update_lead(
        str(lead_id), actor_id=current_user["user_id"], **changes
    )
    return LeadResponse(**updated)


@router.delete(
    "/leads/{lead_id}",
    status_code=http_status.HTTP_204_NO_CONTENT,
    summary="Delete a lead",
)
async def delete_lead(
    lead_id: UUID,
    current_user: Dict[str, Any] = Depends(require_admin),
) -> None:
    """Delete a lead and the enquiry it came from. Administrator only."""
    await get_submission_service().delete_lead(
        str(lead_id), actor_id=current_user["user_id"]
    )

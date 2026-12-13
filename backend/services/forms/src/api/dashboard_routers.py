"""Admin dashboard reads.

Thin like the other back-office routers: the guard lives here, the query and
its cache live in ``services/dashboard_service``, and typed domain exceptions
bubble up to the handlers registered by the API gateway.

One endpoint today: the follow-up queue. It is a *read* of leads, so every staff
role may call it — analysts and the viewer account included — exactly as they may
read the leads table.
"""

from typing import Any, Dict

from fastapi import APIRouter, Depends, Query

from backend.libs.auth.permissions import UserRole, require_role
from backend.services.forms.src.api.schemas import FollowupQueueResponse
from backend.services.forms.src.services.dashboard_service import (
    CACHE_TTL_SECONDS,
    DEFAULT_WINDOW_DAYS,
    MAX_ITEMS,
    MAX_WINDOW_DAYS,
    get_dashboard_service,
)

router = APIRouter(prefix="/api/v1/dashboard", tags=["Dashboard"], redirect_slashes=False)

_DASHBOARD_READERS = require_role(UserRole.ADMIN, UserRole.EDITOR, UserRole.VIEWER)


@router.get(
    "/followups",
    response_model=FollowupQueueResponse,
    summary="Leads due a follow-up",
)
async def list_followups(
    days: int = Query(
        DEFAULT_WINDOW_DAYS,
        ge=1,
        le=MAX_WINDOW_DAYS,
        description="How far ahead to look, in days (1-90)",
    ),
    include_spam: bool = Query(
        False, description="Spam-labelled leads are hidden unless requested"
    ),
    limit: int = Query(
        MAX_ITEMS,
        ge=1,
        le=MAX_ITEMS,
        description="Safety cap on rows returned with the full drawer payload",
    ),
    refresh: bool = Query(
        False,
        description=f"Skip the cached copy (reused for {CACHE_TTL_SECONDS}s) and rebuild",
    ),
    _: Dict[str, Any] = Depends(_DASHBOARD_READERS),
) -> FollowupQueueResponse:
    """Two populations, overdue first.

    * follow-up date inside the coming window — whatever the lead's status;
    * follow-up date in the past — only while the lead is still ``active``.

    Each row carries what the lead drawer renders (submission detail, pipeline
    state, the Calendly appointment, the tracking that brought it in, and the
    reserved slots for notes / proposals / documents / workflows), so the client
    can open a drawer without a second request.
    """
    result = await get_dashboard_service().followup_queue(
        days=days,
        include_spam=include_spam,
        limit=limit,
        refresh=refresh,
    )
    return FollowupQueueResponse(**result)

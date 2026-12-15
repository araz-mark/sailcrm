"""Staff-facing booking reads.

Staff see the diary, open an appointment and read the answers that were filed
against the lead. Admins and editors can also cancel an appointment (Calendly
first, then the local row) and trigger a reconciliation sweep; viewers read only.
"""

from datetime import datetime
from typing import Any, Dict, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from backend.libs.auth.permissions import UserRole, require_role
from backend.libs.common.logging import get_logger
from backend.services.booking.src.api.schemas import (
    BookingDetail,
    BookingSyncResult,
    BookingSyncStatus,
    CancelBookingRequest,
    ListBookingsResponse,
)
from backend.services.booking.src.services.booking_service import get_booking_service
from backend.services.booking.src.services.calendly_sync_service import (
    get_calendly_sync_service,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/bookings", tags=["Bookings"], redirect_slashes=False)

# An appointment is contact data, not pipeline state: every staff role may read
# it, exactly as it may read a form submission.
_BOOKING_READERS = require_role(UserRole.ADMIN, UserRole.EDITOR, UserRole.VIEWER)
# Cancelling or syncing changes what the diary holds: admin and editor only.
_BOOKING_WRITERS = require_role(UserRole.ADMIN, UserRole.EDITOR)


@router.get(
    "",
    response_model=ListBookingsResponse,
    summary="List bookings",
)
async def list_bookings(
    status: Optional[str] = Query(
        None, max_length=20, description="booked | cancelled | rescheduled | failed"
    ),
    method: Optional[str] = Query(
        None, max_length=20, description="phone | teams | zoom"
    ),
    profession: Optional[str] = Query(
        None, max_length=60, description="Profession slug from the questionnaire"
    ),
    date_from: Optional[datetime] = Query(
        None, alias="from", description="Inclusive lower bound on start_utc"
    ),
    date_to: Optional[datetime] = Query(
        None, alias="to", description="Exclusive upper bound on start_utc"
    ),
    lead_id: Optional[UUID] = Query(None, description="Only this lead's appointments"),
    search: Optional[str] = Query(
        None, max_length=100, description="Match reference, email or full name"
    ),
    sort: Literal["asc", "desc"] = Query(
        "asc", description="asc is the upcoming tab, desc the past one"
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _: Dict[str, Any] = Depends(_BOOKING_READERS),
) -> ListBookingsResponse:
    """The diary, optionally narrowed by state, method, profession or window.

    ``from``/``to`` are what select the Upcoming and Past tabs: the query holds
    no notion of "now", so a page loaded a minute ago still answers the window
    the caller asked for.
    """
    result = await get_booking_service().list_bookings(
        status=status,
        method=method,
        profession=profession,
        date_from=date_from,
        date_to=date_to,
        lead_id=str(lead_id) if lead_id else None,
        search=search,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return ListBookingsResponse(**result)


@router.get(
    "/sync-status",
    response_model=BookingSyncStatus,
    summary="Calendly sync status",
)
async def get_sync_status(
    _: Dict[str, Any] = Depends(_BOOKING_READERS),
) -> BookingSyncStatus:
    """Whether Calendly sync is configured and when it last ran."""
    return BookingSyncStatus(**await get_calendly_sync_service().sync_status())


@router.post(
    "/sync",
    response_model=BookingSyncResult,
    summary="Sync bookings from Calendly",
)
async def sync_bookings(
    past_days: Optional[int] = Query(None, ge=0, le=365),
    future_days: Optional[int] = Query(None, ge=0, le=365),
    _: Dict[str, Any] = Depends(_BOOKING_WRITERS),
) -> BookingSyncResult:
    """Reconcile a window of Calendly events and invitees into the diary."""
    result = await get_calendly_sync_service().run_sync(
        past_days=past_days,
        future_days=future_days,
    )
    return BookingSyncResult(**result)


@router.post(
    "/{booking_id}/cancel",
    response_model=BookingDetail,
    summary="Cancel one booking",
)
async def cancel_booking(
    booking_id: UUID,
    payload: Optional[CancelBookingRequest] = None,
    current_user: Dict[str, Any] = Depends(_BOOKING_WRITERS),
) -> BookingDetail:
    """Cancel the appointment in Calendly, then mirror it in the diary."""
    detail = await get_calendly_sync_service().cancel_booking(
        str(booking_id),
        reason=payload.reason if payload else None,
        actor_id=current_user.get("user_id"),
    )
    return BookingDetail(**detail)


@router.get(
    "/{booking_id}",
    response_model=BookingDetail,
    summary="Get one booking",
)
async def get_booking(
    booking_id: UUID,
    _: Dict[str, Any] = Depends(_BOOKING_READERS),
) -> BookingDetail:
    """The appointment, the Calendly links, the triage and every stored answer."""
    return BookingDetail(**await get_booking_service().get_booking(str(booking_id)))

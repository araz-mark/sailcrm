"""Staff-facing booking reads.

Read-only in this phase (§10): staff see the diary, open an appointment and read
the answers that were filed against the lead. Cancelling or rescheduling is
deliberately absent — it belongs to the Calendly webhook work in P5, so no staff
action can drift from the calendar we did not author.

Every role may read; nothing here writes.
"""

from datetime import datetime
from typing import Any, Dict, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from backend.libs.auth.permissions import UserRole, require_role
from backend.libs.common.logging import get_logger
from backend.services.booking.src.api.schemas import BookingDetail, ListBookingsResponse
from backend.services.booking.src.services.booking_service import get_booking_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/bookings", tags=["Bookings"], redirect_slashes=False)

# An appointment is contact data, not pipeline state: every staff role may read
# it, exactly as it may read a form submission.
_BOOKING_READERS = require_role(UserRole.ADMIN, UserRole.EDITOR, UserRole.VIEWER)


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

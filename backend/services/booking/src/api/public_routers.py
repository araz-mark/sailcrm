"""The booking wizard's four public calls.

Nothing here needs a bearer token: the wizard runs in a browser on the marketing
site. What makes that acceptable lives outside this module — the CSRF allowlist
entries, the exact-path rate limits, the CORS origin list and the reCAPTCHA
verdict on ``/confirm`` — so every handler stays thin and lets a typed exception
from the service become the platform envelope.

The draft token is a header (``X-Booking-Draft``) and never a query string: a
token in a URL ends up in referrers, access logs and browser history, and it is
the only thing standing between a draft and whoever can read it.
"""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi import status as http_status

from backend.libs.common.logging import get_logger
from backend.services.booking.src.api.schemas import (
    AvailabilityResponse,
    BookingResponse,
    DraftResponse,
    DraftStateResponse,
)
from backend.services.booking.src.domain.schemas import ConfirmRequest, DraftSaveRequest
from backend.services.booking.src.services.availability_service import (
    get_availability_service,
)
from backend.services.booking.src.services.booking_service import get_booking_service
from backend.services.booking.src.services.draft_service import get_draft_service

logger = get_logger(__name__)

public_router = APIRouter(
    prefix="/api/v1/public/booking", tags=["Public Booking"], redirect_slashes=False
)

# The wizard re-reads the diary as the visitor pages by fortnight; a month is
# Calendly's own ceiling and the service clamps anything larger.
DEFAULT_DAYS = 14
MAX_DAYS = 31


def _client_ip(request: Request) -> Optional[str]:
    """Best-effort caller address, proxy-aware (same order as intake).

    Only ever stored as a salted hash; it is read here for the reCAPTCHA verdict
    and the booking's bot evidence.
    """
    for header in ("cf-connecting-ip", "x-forwarded-for"):
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()
    return request.client.host if request.client else None


def _token(header_token: Optional[str], body_token: Optional[str]) -> str:
    """The draft token, from the header first and the body as a fallback.

    ``/confirm`` sends it in the body because the wizard already has it in hand;
    ``/draft`` can only use the header.
    """
    return (header_token or body_token or "").strip()


@public_router.get(
    "/availability",
    response_model=AvailabilityResponse,
    summary="Read the diary for a window",
)
async def get_availability(
    date_from: Optional[date] = Query(
        None,
        alias="from",
        description="First day of the window, in the wizard's zone. Defaults to today.",
    ),
    days: int = Query(
        DEFAULT_DAYS,
        ge=1,
        le=MAX_DAYS,
        description="Length of the window in days (Calendly allows at most 31).",
    ),
) -> AvailabilityResponse:
    """Bookable instants for one window, from a short-lived cache.

    The service answers ``503 CALENDAR_UNAVAILABLE`` with a ``Retry-After`` when
    Calendly cannot be read, which is the wizard's cue to show the phone number
    and the fallback link instead of an empty diary.
    """
    payload = await get_availability_service().availability(date_from, days)
    return AvailabilityResponse(**payload)


@public_router.post(
    "/drafts",
    response_model=DraftResponse,
    status_code=http_status.HTTP_201_CREATED,
    summary="Create a draft, or autosave one",
)
async def save_draft(
    payload: DraftSaveRequest,
    response: Response,
) -> DraftResponse:
    """Create a draft (no ``token``) or patch the one the browser holds.

    A create answers ``201`` and includes the token — the only time it is ever
    returned. A patch answers ``200``: nothing new was created, and the caller
    already knows the token it sent.
    """
    result = await get_draft_service().save(payload)
    if not result.get("token"):
        response.status_code = http_status.HTTP_200_OK
    return DraftResponse(**result)


@public_router.get(
    "/draft",
    response_model=DraftStateResponse,
    summary="Resume a draft",
)
async def get_draft(
    x_booking_draft: Optional[str] = Header(
        None,
        alias="X-Booking-Draft",
        description="The draft token the wizard was given on create",
    ),
) -> DraftStateResponse:
    """The whole resumable state, or ``404`` for a token we do not know.

    A ``404`` rather than a ``403`` on purpose: a stale or invented token has no
    privilege to distinguish, and this is not a login.
    """
    return DraftStateResponse(**await get_draft_service().get(_token(x_booking_draft, None)))


@public_router.post(
    "/confirm",
    response_model=BookingResponse,
    status_code=http_status.HTTP_201_CREATED,
    summary="Book the call behind a draft",
)
async def confirm_booking(
    payload: ConfirmRequest,
    request: Request,
    response: Response,
    x_booking_draft: Optional[str] = Header(
        None,
        alias="X-Booking-Draft",
        description="The draft token, when it is not in the body",
    ),
) -> BookingResponse:
    """Create the Calendly invitee, the booking, its answers and its lead.

    ``201`` on success, ``200`` on an idempotent replay, ``400`` on validation,
    ``409`` on a lost slot or a booking already in flight, ``502`` on an outcome
    Calendly did not answer, ``503`` on a calendar or verifier we cannot reach.
    """
    result = await get_booking_service().confirm(
        payload,
        token=_token(x_booking_draft, payload.token),
        client_ip=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
        # Cloudflare's city headers answer directly when proxied; the resolver
        # falls back to one HTTPS lookup for the address.
        request_headers=request.headers,
    )
    if result.get("replay"):
        response.status_code = http_status.HTTP_200_OK
    return BookingResponse(**result)

"""HTTP-facing models for the booking endpoints.

Request bodies live in ``domain.schemas`` because the services consume them; this
module is only what goes back over the wire. Two shapes are deliberate:

* the public responses repeat the vocabulary the wizard already uses — ``method``
  rather than ``meeting_method``, UTC instants rather than local ones — so the
  browser never has to translate between the wizard and the CRM;
* the staff reads mirror the ``bookings`` table (see §5) with the contact
  columns joined in, because a staff row is "the appointment and who it is for".

Nothing here is a database model: a column can be added to Postgres without
changing the API, and vice versa.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


# ===========================================
# PUBLIC WIZARD
# ===========================================

class AvailabilityResponse(BaseModel):
    """The diary for one window, as ``GET /availability`` answers it.

    ``slots`` are UTC instants on minute boundaries; the wizard buckets them into
    London dates locally, which keeps Daylight Saving a browser concern and means
    the payload is identical for every visitor in the same fortnight.
    """

    event_type: Optional[str] = Field(None, description="The Calendly event type the slots belong to")
    duration_minutes: Optional[int] = Field(None, description="Length of the call, from the event type")
    timezone: str = Field("Europe/London", description="Zone the wizard renders the slots in")
    slots: List[str] = Field(default_factory=list, description="Bookable instants, ``YYYY-MM-DDTHH:MM:SSZ``")
    cached_at: Optional[datetime] = Field(None, description="When this window was read from Calendly")


class DraftResponse(BaseModel):
    """The result of a create or an autosave.

    ``token`` is present exactly once, on create: only its digest is stored, so
    the browser has to keep it. A patch answers ``200`` without a token, because
    nothing new was created and the caller already has one.
    """

    model_config = ConfigDict(extra="ignore")

    token: Optional[str] = Field(None, description="Opaque draft token; returned on create only")
    status: str
    expires_at: datetime
    created_at: datetime
    updated_at: datetime


class ContactState(BaseModel):
    """The contact block as the wizard left it, raw phone included."""

    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[str] = None
    telephone: Optional[str] = Field(None, description="As typed; the E.164 form is stored beside it")


class DraftStateResponse(BaseModel):
    """Everything needed to put the visitor back where they left off."""

    status: str
    profession: Optional[str] = None
    method: Optional[str] = None
    slot_start: Optional[datetime] = None
    invitee_timezone: Optional[str] = None
    contact: ContactState = Field(default_factory=ContactState)
    answers: Dict[str, Any] = Field(default_factory=dict)
    quote_reference: Optional[str] = None
    source_page: Optional[str] = None
    expires_at: datetime
    created_at: datetime
    updated_at: datetime


class BookingResponse(BaseModel):
    """A confirmed appointment.

    ``replay`` is true when the draft was already booked and this call created
    nothing: the visitor pressed the button twice and must still see success.
    ``questions_skipped`` mirrors the escape hatch (decision D6).
    """

    booking_ref: str
    status: str
    start_utc: datetime
    end_utc: datetime
    duration_minutes: int
    timezone: str
    method: str
    join_url: Optional[str] = None
    cancel_url: Optional[str] = None
    reschedule_url: Optional[str] = None
    lead_id: str
    replay: bool = False
    questions_skipped: bool = False


# ===========================================
# STAFF READS
# ===========================================

class PaginationMeta(BaseModel):
    """Page metadata, matching the submissions list's shape."""

    page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_prev: bool


class BookingSummary(BaseModel):
    """One row of the staff table: when, who, what, and where to join.

    The derived triage and the ``location_fallback`` flag are carried on the
    row as well as on the detail, so a lead's page can show its discovery call
    without a second request, and staff see before dialling that a phone call
    was confirmed on the event type's default location.
    """

    id: UUID
    booking_ref: str
    status: str
    start_utc: datetime
    end_utc: datetime
    duration_minutes: int
    method: str
    profession: Optional[str] = None
    invitee_timezone: Optional[str] = None
    questions_skipped: bool = False
    location_fallback: bool = False
    qualification: Dict[str, Any] = Field(default_factory=dict)
    join_url: Optional[str] = None
    cancel_url: Optional[str] = None
    reschedule_url: Optional[str] = None
    lead_id: UUID
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[str] = None
    telephone: Optional[str] = None
    sector: Optional[str] = None
    source_page: Optional[str] = None
    # website | calendly_sync — a meeting imported by the sync, or a wizard booking.
    source: str = "website"
    cancelled_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None
    cancelled_by: Optional[str] = None
    last_synced_at: Optional[datetime] = None
    rescheduled_from_id: Optional[UUID] = None
    rescheduled_to_id: Optional[UUID] = None
    created_at: datetime


class CancelBookingRequest(BaseModel):
    """Optional note sent to Calendly when staff cancels an appointment."""

    reason: Optional[str] = Field(None, description="Why the call was cancelled")


class BookingSyncResult(BaseModel):
    """Outcome of one reconciliation sweep (``POST /bookings/sync``)."""

    imported: int = 0
    updated: int = 0
    cancelled: int = 0
    rescheduled: int = 0
    unchanged: int = 0
    skipped: int = 0
    scanned_events: int = 0
    scanned_invitees: int = 0
    pending_webhooks: int = 0
    last_synced_at: datetime


class BookingSyncStatus(BaseModel):
    """What the diary banner needs: configuration, last sweep, inbox depth."""

    configured: bool = False
    sync_configured: bool = False
    sync_enabled: bool = False
    webhook_configured: bool = False
    last_synced_at: Optional[datetime] = None
    last_webhook_at: Optional[datetime] = None
    pending_webhooks: int = 0


class BookingAnswer(BaseModel):
    """One stored answer, with the wording it was answered against.

    ``answer_values`` keeps the option slugs the visitor chose because that is
    what a report queries on; ``answer_labels`` is the same list in the words
    they saw, resolved from the questionnaire on read.
    """

    question_id: str
    section: str
    section_label: Optional[str] = Field(None, description="Heading the visitor answered under")
    question_label: str
    answer_type: str
    answer_values: List[str] = Field(default_factory=list)
    answer_labels: List[str] = Field(default_factory=list)
    answer_text: Optional[str] = None
    position: int = 0


class UnansweredQuestion(BaseModel):
    """A question the visitor was asked and did not answer."""

    question_id: str
    section: str
    section_label: Optional[str] = None
    question_label: str


class BookingDetail(BookingSummary):
    """The appointment plus its Calendly handles and answers."""

    provider: str = "calendly"
    event_type_uri: Optional[str] = None
    location_kind: Optional[str] = None
    location_value: Optional[str] = None
    event_uri: Optional[str] = None
    invitee_uri: Optional[str] = None
    updated_at: Optional[datetime] = None
    answers: List[BookingAnswer] = Field(default_factory=list)
    unanswered: List[UnansweredQuestion] = Field(default_factory=list)


class ListBookingsResponse(BaseModel):
    """Paginated bookings."""

    items: List[BookingSummary]
    meta: PaginationMeta


__all__ = [
    "AvailabilityResponse",
    "BookingAnswer",
    "BookingDetail",
    "BookingResponse",
    "BookingSummary",
    "BookingSyncResult",
    "BookingSyncStatus",
    "CancelBookingRequest",
    "ContactState",
    "DraftResponse",
    "DraftStateResponse",
    "ListBookingsResponse",
    "PaginationMeta",
    "UnansweredQuestion",
]

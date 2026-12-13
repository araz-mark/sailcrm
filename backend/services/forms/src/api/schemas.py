"""Form intake and lead schemas.

``LeadIntakeRequest`` (the body the site posts) lives in ``domain.schemas``
because the service consumes it. This module holds the HTTP-facing models:
the intake acknowledgement and everything staff screens read back, mirroring
the projections in ``backend.libs.contracts.models.form_submission``.
"""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.libs.contracts.models.form_submission import MAX_SERVICES
from backend.libs.contracts.models.lead import (
    LeadOpenStatus,
    LeadPriority,
)


# ===========================================
# PUBLIC INTAKE
# ===========================================

class LeadIntakeResponse(BaseModel):
    """What the form script shows on success.

    ``duplicate`` is true when the idempotency key had already been seen: the
    caller gets the original record back rather than an error, because from
    the visitor's point of view the enquiry did go through.

    ``accepted`` is the machine-readable verdict: false when the counter's own
    evidence (a filled honeypot, an instant submit, or a reCAPTCHA v3 score
    below ``RECAPTCHA_SCORE_MIN``) filed the lead under the spam stage. It is a
    boolean rather than a stage name on purpose — staff may rename or delete
    stages in Settings, and the site's GA4 conversion must keep working when
    they do. The thank-you is shown either way, so a false positive never turns
    a genuine enquiry away.
    """

    received: bool = True
    id: str = Field(..., description="Submission id")
    lead_id: str = Field(..., description="Lead id")
    stage: str = Field(..., description="Lead stage")
    duplicate: bool = False
    accepted: bool = Field(
        True, description="False when intake filed the lead under the spam stage"
    )


class NewsletterSignupResponse(BaseModel):
    """What the footer script shows on success.

    ``duplicate`` is true when the address was already subscribed: the ticked
    interests were refreshed, so from the visitor's point of view the signup
    went through and the script keeps the thank-you message.
    """

    received: bool = True
    subscribed: bool = True
    duplicate: bool = False


# ===========================================
# STAFF READS
# ===========================================

class LeadSummary(BaseModel):
    """The pipeline state attached to a submission.

    Only the fields every list row carries; the detail response widens this
    with the business columns and milestones. ``stage`` is the slug of a row in
    ``lead_stages`` (see ``/api/v1/lead-stages``), not a closed enum value.
    """

    id: Optional[UUID] = None
    stage: Optional[str] = Field(None, max_length=60, description="Stage slug")
    source: Optional[str] = Field(
        None, max_length=60, description="Source slug from lead_sources, null when unclassified"
    )
    owner: Optional[UUID] = None
    priority: Optional[LeadPriority] = None
    followup_date: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class LeadDetail(LeadSummary):
    """The full lead, returned beside a single submission."""

    business_name: Optional[str] = None
    street_address: Optional[str] = None
    city: Optional[str] = None
    postal_code: Optional[str] = None
    website: Optional[str] = None
    role: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    followers: List[UUID] = Field(default_factory=list)
    open_status: Optional[LeadOpenStatus] = None
    closed_at: Optional[datetime] = None
    won_at: Optional[datetime] = None
    cold_lead_at: Optional[datetime] = None


class SubmissionSummary(BaseModel):
    """One row in the submissions list.

    ``telephone`` is the normalised E.164 the service could parse;
    ``telephone_raw`` is what the visitor typed and rides along so a table cell
    can still show a number we could not normalise. ``spam_signals`` is why the
    row was filed under the spam stage, which is what the list badges on.
    """

    id: UUID
    form_key: str
    source_page: str
    first_name: str
    last_name: str
    email: str
    telephone: Optional[str] = None
    telephone_raw: Optional[str] = None
    practice_name: Optional[str] = None
    services: List[str] = Field(default_factory=list)
    honeypot_filled: bool = False
    spam_signals: List[str] = Field(default_factory=list)
    created_at: datetime
    lead: LeadSummary


class SubmissionDetail(SubmissionSummary):
    """Everything the enquirer sent, plus the machine context.

    The reCAPTCHA block is the verdict Google returned, stored on the row so a
    spam decision stays explainable. Every field is ``None`` when the token was
    never scored (script blocked, no secret, verifier unreachable) — that is
    *unscored*, not a score of zero.
    """

    lead: LeadDetail
    page_url: Optional[str] = None
    referrer: Optional[str] = None
    sector: Optional[str] = None
    message: Optional[str] = None
    extra: Dict[str, Any] = Field(default_factory=dict)
    payload: Dict[str, Any] = Field(default_factory=dict)
    submitted_in_ms: Optional[int] = None
    user_agent: Optional[str] = None
    client_ip_hash: Optional[str] = None
    # Visitor location, resolved once at intake from the caller's IP. Every
    # field is ``None`` when it could not be resolved (a private address, a
    # throttled provider, a stripped proxy header) — that is "not resolved",
    # never an error, and never a reason to reject the enquiry.
    client_city: Optional[str] = None
    client_region: Optional[str] = None
    client_country_code: Optional[str] = None
    client_geo_source: Optional[str] = None
    idempotency_key: Optional[str] = None
    recaptcha_score: Optional[float] = None
    recaptcha_verified: Optional[bool] = None
    recaptcha_reason: Optional[str] = None
    recaptcha_hostname: Optional[str] = None


class PaginationMeta(BaseModel):
    """Page metadata, matching the staff roster's shape."""

    page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_prev: bool


class ListSubmissionsResponse(BaseModel):
    """Paginated submissions."""

    items: List[SubmissionSummary]
    meta: PaginationMeta


class UpdateLeadRequest(BaseModel):
    """Staff edit of a lead, including corrections to the enquiry it came from.

    Every field is optional and only what was sent is applied, so a caller may
    move the stage without touching the owner and vice versa. The router uses
    ``model_fields_set`` to tell "clear this" apart from "leave it alone".

    The payload spans two tables because the lead view shows one record:
    ``first_name`` … ``referrer`` are the normalised projections on
    ``form_submissions`` (the raw ``payload`` column is never rewritten), while
    the rest are columns on ``leads``. ``form_key`` and ``source_page`` are
    denormalised onto both, so both copies move together.

    Milestones (``closed_at`` / ``won_at`` / ``cold_lead_at``) are deliberately
    absent: the service stamps them when the state changes.
    """

    # Pipeline
    stage: Optional[str] = Field(
        None, max_length=60, description="Slug of an active stage in lead_stages"
    )
    source: Optional[str] = Field(
        None,
        max_length=60,
        description="Slug of an active source in lead_sources; null clears it",
    )
    owner: Optional[UUID] = None
    priority: Optional[LeadPriority] = None
    open_status: Optional[LeadOpenStatus] = None
    followup_date: Optional[datetime] = None
    tags: Optional[List[str]] = Field(None, max_length=20)
    followers: Optional[List[UUID]] = None

    # Lead record
    role: Optional[str] = Field(None, max_length=100)
    business_name: Optional[str] = Field(None, max_length=150)
    street_address: Optional[str] = Field(None, max_length=255)
    city: Optional[str] = Field(None, max_length=100)
    postal_code: Optional[str] = Field(None, max_length=20)
    website: Optional[str] = Field(None, max_length=255)

    # Enquiry corrections — submission projections, not the raw payload
    first_name: Optional[str] = Field(None, min_length=1, max_length=100)
    last_name: Optional[str] = Field(None, min_length=1, max_length=100)
    email: Optional[str] = Field(None, min_length=3, max_length=255)
    telephone: Optional[str] = Field(None, max_length=40)
    message: Optional[str] = Field(None, max_length=5000)
    sector: Optional[str] = Field(None, max_length=40)
    services: Optional[List[str]] = Field(None, max_length=MAX_SERVICES)

    # Attribution — denormalised onto leads as well
    form_key: Optional[str] = Field(None, max_length=40)
    source_page: Optional[str] = Field(None, max_length=255)
    page_url: Optional[str] = Field(None, max_length=2000)
    referrer: Optional[str] = Field(None, max_length=2000)


class LeadResponse(BaseModel):
    """A lead row, including the milestone timestamps."""

    id: UUID
    submission_id: UUID
    stage: str
    source: Optional[str] = Field(None, max_length=60, description="Source slug")
    owner: Optional[UUID] = None
    followers: List[UUID] = Field(default_factory=list)
    form_key: str
    source_page: str
    business_name: Optional[str] = None
    street_address: Optional[str] = None
    city: Optional[str] = None
    postal_code: Optional[str] = None
    website: Optional[str] = None
    role: Optional[str] = None
    priority: LeadPriority
    followup_date: Optional[datetime] = None
    tags: List[str] = Field(default_factory=list)
    open_status: LeadOpenStatus
    closed_at: Optional[datetime] = None
    won_at: Optional[datetime] = None
    cold_lead_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


# ===========================================
# DASHBOARD — FOLLOW-UP QUEUE
# ===========================================

class BookingBrief(BaseModel):
    """The appointment behind a lead, as the dashboard shows it.

    A trimmed view of ``bookings``: enough to say when the call is, how it
    happens and how to join it, without the Calendly payload. The answers
    themselves stay on ``GET /api/v1/bookings/{id}`` — the queue is read by
    every dashboard load and must not carry a whole questionnaire per row.
    """

    id: UUID
    booking_ref: str
    status: str
    meeting_method: str
    profession: Optional[str] = None
    start_utc: datetime
    end_utc: datetime
    duration_minutes: int
    invitee_timezone: str
    location_kind: Optional[str] = None
    location_value: Optional[str] = None
    location_fallback: bool = False
    join_url: Optional[str] = None
    cancel_url: Optional[str] = None
    reschedule_url: Optional[str] = None
    questions_skipped: bool = False
    answers_count: int = 0
    created_at: datetime


class MarketingTouchBrief(BaseModel):
    """One marketing touch, flattened for the lead drawer's Tracking block."""

    source: Optional[str] = None
    channel: Optional[str] = None
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    utm_campaign: Optional[str] = None
    gclid: Optional[str] = None
    fbclid: Optional[str] = None
    landing_url: Optional[str] = None
    occurred_at: Optional[datetime] = None


class LeadTracking(BaseModel):
    """How this enquiry arrived, from the submission and its attribution row.

    The submission columns (``page_url``/``referrer``/``source_page``) are what
    intake captured; ``first_touch``/``last_touch`` are the campaign evidence
    written by tracking, and every field is empty when the visitor refused
    analytics consent.
    """

    page_url: Optional[str] = None
    referrer: Optional[str] = None
    source_page: str
    form_key: str
    website: Optional[str] = None
    visitor_id: Optional[UUID] = None
    session_id: Optional[UUID] = None
    first_touch: Optional[MarketingTouchBrief] = None
    last_touch: Optional[MarketingTouchBrief] = None


class LeadRelatedStub(BaseModel):
    """Reserved sections of the lead drawer, empty until they are built.

    The dashboard returns the complete drawer from one cached read, so the
    sections that will grow later (notes, proposals, documents, workflows) get
    their slot now: adding one is a loader in
    ``DashboardService._load_related`` and no change to the response contract,
    and the client never has to discover a missing key.
    """

    notes: List[Dict[str, Any]] = Field(default_factory=list)
    proposals: List[Dict[str, Any]] = Field(default_factory=list)
    documents: List[Dict[str, Any]] = Field(default_factory=list)
    workflows: List[Dict[str, Any]] = Field(default_factory=list)


class FollowupLead(SubmissionDetail):
    """One lead due a follow-up, with everything its drawer renders.

    Extends the submission detail the leads table already returns, so the
    dashboard can open a drawer without a second round trip: ``bucket`` says
    whether the date has passed, ``booking`` is the call staff care about next,
    ``bookings`` is the full history for that lead.
    """

    bucket: Literal["overdue", "upcoming"]
    days_from_now: Optional[int] = Field(
        None, description="Whole days until the follow-up; negative when overdue"
    )
    booking: Optional[BookingBrief] = None
    bookings: List[BookingBrief] = Field(default_factory=list)
    tracking: LeadTracking
    related: LeadRelatedStub = Field(default_factory=LeadRelatedStub)


class FollowupQueueMeta(BaseModel):
    """How this queue was built, so the client can show its freshness."""

    window_days: int
    include_spam: bool
    limit: int
    total_items: int
    overdue_items: int
    upcoming_items: int
    generated_at: datetime
    ttl_seconds: int = Field(..., description="How long the cached copy is reused")
    cached: bool = Field(False, description="True when served from Redis")


class FollowupQueueResponse(BaseModel):
    """The dashboard's follow-up queue."""

    items: List[FollowupLead]
    meta: FollowupQueueMeta


# ===========================================
# LEAD STAGES
# ===========================================

class CreateLeadStageRequest(BaseModel):
    """Administrator payload for a new pipeline stage."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=80,
        description="Stage name staff see, e.g. 'Email sent'",
    )
    position: Optional[int] = Field(
        None, ge=0, description="0-based order; appended to the pipeline when omitted"
    )


class UpdateLeadStageRequest(BaseModel):
    """Edit a stage's label, order or visibility. The slug never changes."""

    name: Optional[str] = Field(None, min_length=1, max_length=80)
    position: Optional[int] = Field(None, ge=0)
    is_active: Optional[bool] = Field(
        None, description="Inactive stages stay on stored leads but leave the dropdowns"
    )


class ReorderLeadStagesRequest(BaseModel):
    """The whole pipeline, in the order staff dragged it into.

    Every stage must appear exactly once: a partial list would leave unnamed
    gaps in the order, and the backend refuses it rather than guessing.
    """

    ids: List[UUID] = Field(
        ..., min_length=1, description="Stage ids, first stage first"
    )


class LeadStageResponse(BaseModel):
    """One stored pipeline stage."""

    id: UUID
    slug: str = Field(..., description="Immutable identifier stored on leads")
    name: str = Field(..., description="Label staff see")
    position: int = Field(..., ge=0, description="0-based order in the pipeline")
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "6d5c4b3a-2f1e-4d3c-8b7a-9f0e1d2c3b4a",
                "slug": "meeting_booked",
                "name": "Meeting booked",
                "position": 3,
                "is_active": True,
            }
        }
    )


class ListLeadStagesResponse(BaseModel):
    """Every stage in pipeline order (inactive ones included)."""

    items: List[LeadStageResponse]


# ===========================================
# LEAD SOURCES
# ===========================================

class CreateLeadSourceRequest(BaseModel):
    """Administrator payload for a new marketing source."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=80,
        description="Source name staff see, e.g. 'Google Ads'",
    )
    position: Optional[int] = Field(
        None, ge=0, description="0-based order; appended to the list when omitted"
    )


class UpdateLeadSourceRequest(BaseModel):
    """Edit a source's label, order or visibility. The slug never changes."""

    name: Optional[str] = Field(None, min_length=1, max_length=80)
    position: Optional[int] = Field(None, ge=0)
    is_active: Optional[bool] = Field(
        None, description="Inactive sources stay on stored leads but leave the dropdowns"
    )


class ReorderLeadSourcesRequest(BaseModel):
    """The whole catalogue, in the order staff dragged it into.

    Every source must appear exactly once: a partial list would leave unnamed
    gaps in the order, and the backend refuses it rather than guessing.
    """

    ids: List[UUID] = Field(
        ..., min_length=1, description="Source ids, first source first"
    )


class LeadSourceResponse(BaseModel):
    """One stored marketing source."""

    id: UUID
    slug: str = Field(..., description="Immutable identifier stored on leads")
    name: str = Field(..., description="Label staff see")
    position: int = Field(..., ge=0, description="0-based order in the dropdown")
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "6d5c4b3a-2f1e-4d3c-8b7a-9f0e1d2c3b4a",
                "slug": "google_ads",
                "name": "Google Ads",
                "position": 0,
                "is_active": True,
            }
        }
    )


class ListLeadSourcesResponse(BaseModel):
    """Every source in display order (inactive ones included)."""

    items: List[LeadSourceResponse]

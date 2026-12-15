"""Online booking records: drafts, confirmed appointments and their answers.

These classes exist so Alembic can see the metadata (``libs/db/migrations/env.py``
imports every model module); the booking service itself talks to Postgres with
raw psycopg cursors, exactly like ``services/forms``. Column types, defaults and
index names therefore have to stay identical to ``0010_bookings`` — ``alembic
check`` is what enforces it.

Four tables, four different lifetimes (BookCallStrategy.md §5):

* ``booking_drafts`` is scratch work: a row is created at step 1 of the wizard
  and patched on every step, so a reload or a detour to the quote page resumes
  in the same place. It is deliberately **not** a lead — an abandoned form must
  never reach the pipeline, so the draft expires instead (decision D7).
* ``bookings`` is the record of what actually happened: which instant, which
  meeting method, which Calendly location kind was accepted (or fell back to the
  event type default), and the cancel/reschedule/join links the visitor was
  given. ``idempotency_key`` is unique because Calendly's ``POST /invitees`` is
  not, which makes it the only thing between a double click and a double
  booking.
* ``booking_question_answers`` snapshots the questionnaire against the lead.
  ``question_label`` and ``answer_type`` are copied at confirm time so editing
  the questionnaire later cannot rewrite what a visitor was asked.
* ``calendly_webhook_events`` is the durable inbox for Calendly webhook
  deliveries: verified and stored synchronously, applied asynchronously, and
  deduplicated on ``(event, payload.uri)`` so redeliveries are no-ops
  (0016_calendly_sync).

Statuses are open strings rather than Postgres enums: adding a state (a new
provider, a rescheduled flow) is a content change, not a migration, which is the
same reason ``leads.stage`` points at a staff-owned table.
"""

import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

from backend.libs.contracts.models.base import Base, BaseModel

# Lifecycle of a draft. ``confirming`` is the guard that stops a second confirm
# from firing while Calendly is still answering the first one.
DRAFT_STATUSES = ("draft", "confirming", "booked", "abandoned", "expired")

# Lifecycle of a confirmed appointment.
BOOKING_STATUSES = ("booked", "cancelled", "rescheduled", "failed")

# How a question was answered, written per row so the render order and widget
# can be reconstructed without the questionnaire file.
ANSWER_TYPES = ("single", "multi", "text", "number")

# How the meeting happens. The method only decides the Calendly ``location``
# sent with the invitee; the slots are identical whichever one is chosen.
MEETING_METHODS = ("phone", "teams", "zoom")


class BookingDraft(BaseModel):
    """Resumable wizard state, addressed by the hash of its token."""

    __tablename__ = "booking_drafts"

    # Only the SHA-256 digest is stored: the token itself is returned once, to
    # the browser, and a database leak cannot be replayed against the API.
    token_hash = Column(Text, nullable=False)
    status = Column(Text, nullable=False, server_default=text("'draft'"))
    # Option slugs from the questionnaire config, never free text.
    profession = Column(Text, nullable=True)
    meeting_method = Column(Text, nullable=True)
    slot_start = Column(DateTime(timezone=True), nullable=True)
    invitee_timezone = Column(Text, nullable=False, server_default=text("'Europe/London'"))

    first_name = Column(Text, nullable=True)
    last_name = Column(Text, nullable=True)
    email = Column(Text, nullable=True)
    # E.164 for dialling and de-duplication; the raw input is kept beside it.
    telephone = Column(Text, nullable=True)
    telephone_raw = Column(Text, nullable=True)

    # {question_id: string[]} plus the ``<qid>__other`` free-text entries.
    answers = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    quote_reference = Column(Text, nullable=True)
    source_page = Column(Text, nullable=True)
    # Where the wizard was opened and how the visitor arrived. They ride into
    # the submission a confirmed booking creates (0011_booking_tracking), so the
    # booking lead carries the same tracking evidence a web enquiry does.
    page_url = Column(Text, nullable=True)
    referrer = Column(Text, nullable=True)
    # Set at confirm. SET NULL: removing a lead must not destroy the draft.
    lead_id = Column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
    )
    # now() + 14 days, written by the service; a draft is not kept forever.
    expires_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_booking_drafts_token_hash"),
        Index("ix_booking_drafts_expires_at", "expires_at"),
        Index("ix_booking_drafts_lead_id", "lead_id"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<BookingDraft {self.id} {self.status}>"


class Booking(BaseModel):
    """One confirmed appointment, mirrored into Calendly."""

    __tablename__ = "bookings"

    # Shown to the visitor and used in staff search (SIAL-261215-K7QP2M).
    booking_ref = Column(Text, nullable=False)
    # One booking per draft. SET NULL: the appointment outlives the draft.
    draft_id = Column(
        UUID(as_uuid=True),
        ForeignKey("booking_drafts.id", ondelete="SET NULL"),
        nullable=True,
    )
    # CASCADE: deleting the lead removes its appointment, which only exists to
    # describe that lead's call.
    lead_id = Column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider = Column(Text, nullable=False, server_default=text("'calendly'"))
    meeting_method = Column(Text, nullable=False)
    # Slug, for reporting by profession.
    profession = Column(Text, nullable=True)

    # ``end_utc`` comes from the Calendly event, never start + 30.
    start_utc = Column(DateTime(timezone=True), nullable=False)
    end_utc = Column(DateTime(timezone=True), nullable=False)
    invitee_timezone = Column(Text, nullable=False)
    # Per row so a future second event type is data, not a migration.
    event_type_uri = Column(Text, nullable=False)

    # What we asked Calendly for, and what it gave us.
    location_kind = Column(Text, nullable=True)
    location_value = Column(Text, nullable=True)
    # True when the requested kind was not configured on the event type and the
    # event type default was used — staff must know before dialling.
    location_fallback = Column(Boolean, nullable=False, server_default=text("false"))

    invitee_uri = Column(Text, nullable=True)
    event_uri = Column(Text, nullable=True)
    cancel_url = Column(Text, nullable=True)
    reschedule_url = Column(Text, nullable=True)
    join_url = Column(Text, nullable=True)

    status = Column(Text, nullable=False, server_default=text("'booked'"))
    # The "book without answering the questions" escape hatch (decision D6).
    questions_skipped = Column(Boolean, nullable=False, server_default=text("false"))
    # {"tags": [...], "priority": "high"} — internal only, never shown.
    qualification = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    # Calendly's POST /invitees is not idempotent; this is the double-submit
    # guard. Unique, so a replay collides instead of booking twice.
    idempotency_key = Column(Text, nullable=False)
    # Invitee + event payloads, the evidence for what Calendly accepted.
    raw_response = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    # website | calendly_sync — where the row came from. A wizard confirm adopts
    # a row the sync imported first, upgrading it to ``website``.
    source = Column(Text, nullable=False, server_default=text("'website'"))
    # Cancellation mirrored from Calendly or written by staff.
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancellation_reason = Column(Text, nullable=True)
    cancelled_by = Column(Text, nullable=True)
    # When the reconciliation sweep last confirmed this row matches Calendly.
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    # A reschedule is two invitees delivered in either order; both links are
    # stored so the pair can be joined whichever webhook lands first.
    previous_invitee_uri = Column(Text, nullable=True)
    next_invitee_uri = Column(Text, nullable=True)
    rescheduled_from_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id", ondelete="SET NULL"),
        nullable=True,
    )
    rescheduled_to_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("booking_ref", name="uq_bookings_booking_ref"),
        UniqueConstraint("draft_id", name="uq_bookings_draft_id"),
        UniqueConstraint("invitee_uri", name="uq_bookings_invitee_uri"),
        UniqueConstraint("idempotency_key", name="uq_bookings_idempotency_key"),
        # "What is on today", narrowed by state, person or meeting method.
        # Ascending: Postgres serves the DESC ordering with a backward scan.
        Index("ix_bookings_start_utc", "start_utc"),
        Index("ix_bookings_lead_id_start", "lead_id", "start_utc"),
        Index("ix_bookings_status_start", "status", "start_utc"),
        Index("ix_bookings_meeting_method_start", "meeting_method", "start_utc"),
        Index("ix_bookings_rescheduled_from_id", "rescheduled_from_id"),
        Index("ix_bookings_rescheduled_to_id", "rescheduled_to_id"),
        Index("ix_bookings_event_uri", "event_uri"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Booking {self.booking_ref} {self.status}>"


class BookingQuestionAnswer(Base):
    """One answered question, snapshotted against both booking and lead.

    Not a ``BaseModel``: an answer is append-only evidence, so it has no
    ``updated_at`` column and is never edited after confirm.
    """

    __tablename__ = "booking_question_answers"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    booking_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bookings.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Denormalised so "all answers for a lead" is one index scan.
    lead_id = Column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Stable id from the questionnaire, e.g. current_accountant_status.
    question_id = Column(Text, nullable=False)
    # universal | a … j
    section = Column(Text, nullable=False)
    # Snapshot, so a later wording change does not rewrite history.
    question_label = Column(Text, nullable=False)
    answer_type = Column(Text, nullable=False)
    # Option slugs as chosen.
    answer_values = Column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))
    # Free text, including the "Other — please specify" detail.
    answer_text = Column(Text, nullable=True)
    position = Column(Integer, nullable=False, server_default=text("0"))
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "booking_id",
            "question_id",
            name="uq_booking_answers_booking_question",
        ),
        Index("ix_booking_answers_lead_id", "lead_id"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<BookingQuestionAnswer {self.booking_id} {self.question_id}>"


class CalendlyWebhookEvent(Base):
    """One verified Calendly webhook delivery, stored before it is applied.

    Not a ``BaseModel``: a delivery is append-only evidence (``received_at`` is
    the only creation timestamp) and processing updates the inbox columns in
    place rather than editing the payload.
    """

    __tablename__ = "calendly_webhook_events"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # invitee.created | invitee.canceled
    event_type = Column(Text, nullable=False)
    # f"{event}:{payload.uri}" — a redelivery collides instead of replaying.
    dedupe_key = Column(Text, nullable=False)
    invitee_uri = Column(Text, nullable=True)
    event_uri = Column(Text, nullable=True)
    payload = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    received_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    processed_at = Column(DateTime(timezone=True), nullable=True)
    attempts = Column(Integer, nullable=False, server_default=text("0"))
    last_error = Column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "dedupe_key", name="uq_calendly_webhook_events_dedupe_key"
        ),
        # The processor only looks for pending rows; the partial index stays
        # small as processed deliveries accumulate.
        Index(
            "ix_calendly_webhook_events_pending",
            "received_at",
            postgresql_where=text("processed_at IS NULL"),
        ),
        Index("ix_calendly_webhook_events_received_at", "received_at"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<CalendlyWebhookEvent {self.event_type} {self.dedupe_key}>"

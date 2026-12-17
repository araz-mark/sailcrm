"""Confirm a draft into a real appointment.

This is the only place the API writes to somebody else's system, so the order of
operations is the design (BookCallStrategy.md §6.1):

1. **Lock the draft** and answer an already-booked one from the database. A
   second click must never create a second invitee.
2. **Validate** completeness and the answers before anything leaves the process,
   so a stale or tampered body is rejected without spending a Calendly call.
3. **Verify reCAPTCHA** — a booking is the most abuse-sensitive public write.
4. **Re-check the slot**; a taken slot is a ``409 SLOT_UNAVAILABLE`` the wizard
   can act on, not a generic failure.
5. **Mark the draft ``confirming`` and commit.** The lock is released before the
   network hop, so a slow Calendly cannot hold a row lock, while a second click
   still sees ``confirming`` and is told to wait.
6. **Book**, retrying once without ``location`` when Calendly says the kind is
   not configured on the event type (the visitor's slot matters more than the
   room).
7. **Enrich** best-effort: the canonical end time and join URL are nice, never
   required.
8. **Persist** the booking, its answers and the lead in one transaction, then
   flip the draft to ``booked``.

Every failure path names an outcome the wizard can render: ``400`` validation,
``409`` lost slot or a booking already in flight, ``502`` an outcome we cannot
know, ``503`` a calendar or verifier we cannot reach.
"""

from __future__ import annotations

import asyncio
import math
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Tuple

from psycopg import errors as psycopg_errors
from psycopg.types.json import Jsonb

from backend.libs.cache import store as cache
from backend.libs.cache.list_revision import (
    current_revision,
    invalidate_crm_lists,
    list_cache_key,
)
from backend.libs.common.background import spawn
from backend.libs.common.config import get_config
from backend.libs.common.exceptions import BusinessLogicException, ErrorCode, ValidationException
from backend.libs.common.logging import get_logger
from backend.libs.common.utils import hash_client_ip
from backend.libs.db.connection import get_db_connection
from backend.libs.integrations.calendly.client import (
    CalendlyAuthError,
    CalendlyClient,
    CalendlyError,
    CalendlyLocationKindError,
    CalendlyRateLimitError,
    CalendlyUnavailableError,
    CalendlyValidationError,
    location_for_method,
)
from backend.libs.integrations.geoip import GeoLocation, resolve_client_location
from backend.libs.security import recaptcha as recaptcha_verifier
from backend.services.booking.src.domain import qualification as qualification_rules
from backend.services.booking.src.domain import questionnaire, refs
from backend.services.booking.src.domain.schemas import ConfirmRequest
from backend.services.booking.src.services.availability_service import (
    AvailabilityService,
    get_availability_service,
    to_iso_z,
)
from backend.services.booking.src.services.draft_service import (
    DRAFT_COLUMNS,
    draft_state,
    hash_token,
)
from backend.services.booking.src.services.lead_service import (
    MEETING_BOOKED_STAGE,
    resolve_or_create,
)
from backend.services.forms.src.services.dashboard_service import (
    invalidate_followup_queue,
)
from backend.services.forms.src.services.stage_service import get_stage_service
from backend.services.notifications.src.services.notification_service import (
    notify_booking_created,
)

logger = get_logger(__name__)

# Human-readable reference. Unambiguous alphabet: a reference gets read over the
# phone, so O/0 and I/1 must not both appear.
_REF_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_REF_LENGTH = 6

# Bounded attempts at a unique reference before giving up; a collision needs a
# same-day reference AND the same six characters, so three is generous.
_REF_ATTEMPTS = 3

# Retry hint for a calendar or verifier we could not reach.
_RETRY_AFTER = "30"

# Staff list projection: the appointment, who it is for, and the links staff
# follow before or after the call. One query, no N+1.
_LIST_COLUMNS = """
    b.id, b.booking_ref, b.status, b.start_utc, b.end_utc, b.meeting_method,
    b.profession, b.invitee_timezone, b.questions_skipped, b.join_url,
    b.cancel_url, b.reschedule_url, b.lead_id, b.created_at,
    b.location_fallback, b.qualification, b.source, b.cancelled_at,
    b.cancellation_reason, b.cancelled_by, b.last_synced_at,
    b.rescheduled_from_id, b.rescheduled_to_id,
    fs.first_name, fs.last_name, fs.email, fs.telephone, fs.sector,
    fs.source_page
"""

# The evidence a staff drawer shows, plus the Calendly handles.
_DETAIL_COLUMNS = """
    b.id, b.booking_ref, b.provider, b.status, b.start_utc, b.end_utc,
    b.meeting_method, b.profession, b.invitee_timezone, b.event_type_uri,
    b.location_kind, b.location_value, b.location_fallback,
    b.questions_skipped, b.join_url, b.cancel_url, b.reschedule_url,
    b.event_uri, b.invitee_uri, b.qualification, b.lead_id, b.created_at,
    b.updated_at, b.source, b.cancelled_at, b.cancellation_reason,
    b.cancelled_by, b.last_synced_at, b.rescheduled_from_id,
    b.rescheduled_to_id,
    fs.first_name, fs.last_name, fs.email, fs.telephone,
    fs.sector, fs.source_page
"""

_ANSWER_COLUMNS = """
    question_id, section, question_label, answer_type, answer_values,
    answer_text, position
"""

# Diary list cache: same cache-aside pattern as the dashboard queue, keyed by
# the shared CRM list revision (see libs/cache/list_revision.py).
LIST_CACHE_TTL_SECONDS = max(1, int(os.getenv("BOOKINGS_LIST_CACHE_TTL_SECONDS", "45")))
_LIST_CACHE_NAMESPACE = "bookings:list"


def build_booking_filter(
    *,
    status: Optional[str] = None,
    method: Optional[str] = None,
    profession: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    lead_id: Optional[str] = None,
    search: Optional[str] = None,
) -> Tuple[str, List[Any]]:
    """WHERE clause selecting diary rows, and its parameters."""
    where: List[str] = []
    values: List[Any] = []

    if status:
        where.append("b.status = %s")
        values.append(status)
    if method:
        where.append("b.meeting_method = %s")
        values.append(method)
    if profession:
        where.append("b.profession = %s")
        values.append(profession)
    if date_from is not None:
        where.append("b.start_utc >= %s")
        values.append(date_from)
    if date_to is not None:
        where.append("b.start_utc < %s")
        values.append(date_to)
    if lead_id:
        where.append("b.lead_id = %s")
        values.append(lead_id)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        # All three branches have trigram GIN indexes (migrations 0002/0017).
        where.append(
            "(b.booking_ref ILIKE %s OR fs.email ILIKE %s"
            " OR (fs.first_name || ' ' || fs.last_name) ILIKE %s)"
        )
        values.extend([pattern, pattern, pattern])

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    return where_sql, values


def _moment_key(value: Any) -> str:
    """Stable cache-key fragment for a timestamp parameter."""
    if value is None:
        return "-"
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _bookings_cache_key(
    *,
    revision: int,
    status: Optional[str],
    method: Optional[str],
    profession: Optional[str],
    date_from: Optional[datetime],
    date_to: Optional[datetime],
    lead_id: Optional[str],
    search: Optional[str],
    sort: str,
    page: int,
    page_size: int,
) -> str:
    # ILIKE is case-insensitive, so "SIAL" and "sial" share one cache entry.
    normalised_search = (search or "").strip().lower() or "-"
    return list_cache_key(
        _LIST_CACHE_NAMESPACE,
        revision,
        "p", page,
        "n", page_size,
        "st", status or "-",
        "m", method or "-",
        "pr", profession or "-",
        "df", _moment_key(date_from),
        "dt", _moment_key(date_to),
        "lead", lead_id or "-",
        "q", normalised_search,
        "sort", sort,
    )


def _duration_minutes(start: datetime, end: datetime) -> int:
    return int((end - start).total_seconds() // 60)


def _summary(row: Mapping[str, Any]) -> Dict[str, Any]:
    """One staff list row, in the same vocabulary as the confirm response.

    The triage and the ``location_fallback`` flag ride along with every row: a
    lead's page shows its discovery call from the list query alone, and staff
    must see that a phone call was confirmed on the event type's default
    location before they dial.
    """
    return {
        "id": str(row["id"]),
        "booking_ref": row["booking_ref"],
        "status": row["status"],
        "start_utc": row["start_utc"],
        "end_utc": row["end_utc"],
        "duration_minutes": _duration_minutes(row["start_utc"], row["end_utc"]),
        "method": row["meeting_method"],
        "profession": row["profession"],
        "invitee_timezone": row["invitee_timezone"],
        "questions_skipped": bool(row["questions_skipped"]),
        "location_fallback": bool(row["location_fallback"]),
        "qualification": dict(row["qualification"] or {}),
        "join_url": row["join_url"],
        "cancel_url": row["cancel_url"],
        "reschedule_url": row["reschedule_url"],
        "lead_id": str(row["lead_id"]),
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "email": row["email"],
        "telephone": row["telephone"],
        "sector": row["sector"],
        "source_page": row["source_page"],
        "source": row["source"] or "website",
        "cancelled_at": row["cancelled_at"],
        "cancellation_reason": row["cancellation_reason"],
        "cancelled_by": row["cancelled_by"],
        "last_synced_at": row["last_synced_at"],
        "rescheduled_from_id": (
            str(row["rescheduled_from_id"])
            if row["rescheduled_from_id"] is not None
            else None
        ),
        "rescheduled_to_id": (
            str(row["rescheduled_to_id"])
            if row["rescheduled_to_id"] is not None
            else None
        ),
        "created_at": row["created_at"],
    }


def _answer(row: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "question_id": row["question_id"],
        "section": row["section"],
        "question_label": row["question_label"],
        "answer_type": row["answer_type"],
        "answer_values": list(row["answer_values"] or []),
        "answer_text": row["answer_text"],
        "position": int(row["position"]),
    }


def _answer_evidence(
    profession_id: Optional[str],
    rows: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Label the stored answers and name the questions nobody answered.

    A row keeps the slugs the visitor chose, which is what reports query on;
    staff need the wording, and the only copy of it is the questionnaire the
    visitor actually saw (D5). So the labels are resolved here on read instead
    of being snapshotted alongside every row: a reworded option then shows its
    current wording, while ``question_label`` still records the question as it
    was put to this visitor.

    ``unanswered`` is the other half of the same document: staff should see a
    question that was put and skipped, not infer it from a missing row. A
    booking made through the escape hatch answered nothing, and the drawer says
    so instead of listing the whole bank.
    """
    labels = questionnaire.section_labels()
    questions: Tuple[questionnaire.Question, ...] = ()
    if profession_id:
        try:
            questions = questionnaire.questions_for(profession_id)
        except ValidationException:
            # A profession retired from the catalogue must not break the
            # drawer: the answers are still stored, only the wording is gone.
            logger.warning("booking.detail.unknown_profession: %s", profession_id)
    by_id = {question.id: question for question in questions}

    answers: List[Dict[str, Any]] = []
    for row in rows:
        question = by_id.get(row["question_id"])
        answer_labels = []
        for value in row["answer_values"]:
            option = question.option(value) if question else None
            answer_labels.append(option.label if option else value)
        answers.append(
            {
                **row,
                "answer_labels": answer_labels,
                "section_label": labels.get(row["section"], row["section"]),
            }
        )

    answered = {row["question_id"] for row in rows}
    unanswered = [
        {
            "question_id": question.id,
            "question_label": question.label,
            "section": question.section,
            "section_label": labels.get(question.section, question.section),
        }
        for question in questions
        if question.id not in answered
    ]
    return answers, unanswered


def _uncertain(draft_id: Any) -> BusinessLogicException:
    return BusinessLogicException(
        "We could not confirm your booking automatically. Our team will call you to confirm it.",
        error_code=ErrorCode.BOOKING_UNCERTAIN,
        http_status=502,
        details={"draft_id": str(draft_id)},
    )


class _UncertainBooking(Exception):
    """Calendly did not answer, so we do not know whether it booked.

    Internal marker rather than an API exception: the caller turns it into the
    ``502 BOOKING_UNCERTAIN`` envelope and deliberately leaves the draft in
    ``confirming`` for staff to reconcile.
    """


def _unavailable(message: str) -> BusinessLogicException:
    return BusinessLogicException(
        message,
        error_code=ErrorCode.BOOKING_UNAVAILABLE,
        http_status=503,
        headers={"Retry-After": _RETRY_AFTER},
    )


def _slot_taken() -> BusinessLogicException:
    return BusinessLogicException(
        "That time was just taken. Please choose another.",
        error_code=ErrorCode.SLOT_UNAVAILABLE,
        http_status=409,
    )


def booking_reference(start_utc: datetime) -> str:
    """``SIAL-261215-K7QP2M``: the date of the call plus six random characters."""
    stamp = start_utc.astimezone(timezone.utc).strftime("%y%m%d")
    suffix = "".join(secrets.choice(_REF_ALPHABET) for _ in range(_REF_LENGTH))
    return f"SIAL-{stamp}-{suffix}"


def _parse_instant(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc)


def _booking_payload(row: Mapping[str, Any], *, replay: bool) -> Dict[str, Any]:
    """The confirm response, from a stored row."""
    duration = _duration_minutes(row["start_utc"], row["end_utc"])
    return {
        "booking_ref": row["booking_ref"],
        "status": row["status"],
        "start_utc": row["start_utc"],
        "end_utc": row["end_utc"],
        "duration_minutes": duration,
        "timezone": row["invitee_timezone"],
        "method": row["meeting_method"],
        "join_url": row["join_url"],
        "cancel_url": row["cancel_url"],
        "reschedule_url": row["reschedule_url"],
        "lead_id": str(row["lead_id"]),
        "replay": replay,
    }


class BookingService:
    """Turns a draft into a Calendly invitee and a row we own."""

    def __init__(
        self,
        *,
        availability: Optional[AvailabilityService] = None,
        calendar: Optional[CalendlyClient] = None,
        verify_recaptcha: Optional[Any] = None,
    ) -> None:
        self._availability = availability
        self._calendar = calendar
        self._verify_recaptcha = verify_recaptcha or recaptcha_verifier.verify

    # -------------------------------------------------------------- helpers --

    def _diary(self) -> AvailabilityService:
        return self._availability or get_availability_service()

    def _calendly(self) -> CalendlyClient:
        if self._calendar is None:
            self._calendar = CalendlyClient()
        return self._calendar

    def _settings(self):
        return get_config().calendly

    # ------------------------------------------------------------- the flow --

    async def confirm(
        self,
        payload: ConfirmRequest,
        *,
        token: str,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        request_headers: Optional[Mapping[str, str]] = None,
    ) -> Dict[str, Any]:
        """Book the draft behind ``token``. Raises a typed exception on failure.

        ``request_headers`` feeds the best-effort city lookup (Cloudflare's
        headers first, an HTTPS provider otherwise), exactly as website intake
        does; an unresolved address changes nothing.
        """
        if not payload.consent:
            raise ValidationException(
                "Please accept how we use your details to book the call",
                error_code=ErrorCode.REQUIRED_FIELD_MISSING,
                field="consent",
            )

        draft = await self._lock_draft(token)
        if draft["status"] == "booked":
            existing = await self._booking_for_draft(draft["id"])
            if existing is not None:
                return _booking_payload(existing, replay=True)
            # A booked draft with no booking cannot happen (they are written in
            # one transaction), but answering 409 beats answering 500.
            raise BusinessLogicException(
                "This call is already booked.",
                error_code=ErrorCode.BOOKING_ALREADY_CONFIRMED,
                http_status=409,
            )
        if draft["status"] == "confirming":
            raise BusinessLogicException(
                "We are confirming this booking. Please wait a moment.",
                error_code=ErrorCode.BOOKING_IN_PROGRESS,
                http_status=409,
            )

        profession, method, slot = self._completeness(draft)
        answers = (
            {}
            if payload.skip_questions
            else questionnaire.validate(profession.id, draft["answers"] or {})
        )

        verdict, location = await asyncio.gather(
            self._verify_recaptcha(
                payload.recaptcha_token,
                client_ip=client_ip,
            ),
            resolve_client_location(client_ip, headers=request_headers),
        )
        if not verdict.verified:
            raise ValidationException(
                "We could not verify that this request came from you. Please reload and try again.",
                error_code=ErrorCode.RECAPTCHA_REJECTED,
                field="recaptcha_token",
                details=verdict.details(),
            )

        if not await self._diary().is_free(slot):
            raise _slot_taken()

        stage = await get_stage_service().resolve_stage(MEETING_BOOKED_STAGE)
        await self._mark_confirming(draft["id"])

        try:
            invitee, event, fallback = await self._book_in_calendly(draft, profession, method, slot)
        except _UncertainBooking:
            # Do not release: Calendly may hold the appointment, and a retry
            # would book a second one. Staff reconcile a ``confirming`` draft.
            raise _uncertain(draft["id"])
        except BaseException:
            # Every other failure is certain (nothing was booked), so the draft
            # goes back to ``draft`` and the visitor may try again.
            await self._release(draft["id"])
            raise

        start_utc, end_utc = self._instants(slot, event)
        qualification = qualification_rules.classify(answers)

        try:
            result = await self._persist(
                draft=draft,
                profession=profession,
                method=method,
                answers=answers,
                qualification=qualification,
                inquiry=invitee,
                event=event,
                start_utc=start_utc,
                end_utc=end_utc,
                fallback=fallback,
                stage=stage,
                questions_skipped=bool(payload.skip_questions),
                client_ip=client_ip,
                user_agent=user_agent,
                client_location=location,
            )
        except _UncertainBooking:
            raise _uncertain(draft["id"])
        except BaseException:
            # The appointment exists in Calendly but not here. Nothing can undo
            # that safely, so the visitor is told a person will confirm.
            logger.exception(
                "booking.persist_failed: invitee=%s draft=%s",
                invitee.get("uri"),
                draft["id"],
            )
            raise _uncertain(draft["id"])

        self._diary().invalidate()
        return result

    # ----------------------------------------------------------- validation --

    def _completeness(self, draft: Mapping[str, Any]) -> Tuple[refs.Profession, str, datetime]:
        """Everything a booking needs, checked before we call anyone."""
        if not draft.get("profession"):
            raise ValidationException("Choose who the call is for", field="profession")
        if not draft.get("meeting_method"):
            raise ValidationException("Choose how you would like to meet", field="method")
        if not draft.get("slot_start"):
            raise ValidationException("Choose a time for the call", field="slot_start")
        if not draft.get("email"):
            raise ValidationException("Enter an email address", field="contact.email")

        phone_raw = (draft.get("telephone_raw") or "").strip()
        telephone = (draft.get("telephone") or "").strip()
        if draft["meeting_method"] == "phone" and not telephone:
            # We cannot call a number that does not parse: better to say so now
            # than to book a phone call nobody can make.
            raise ValidationException(
                "Enter a phone number we can call you on",
                error_code=ErrorCode.INVALID_FORMAT,
                field="contact.telephone",
                details={"received": phone_raw[:40]} if phone_raw else {},
            )

        profile = refs.profession(draft["profession"])
        method = refs.meeting_method(draft["meeting_method"])
        slot = draft["slot_start"]
        if slot.tzinfo is None:
            slot = slot.replace(tzinfo=timezone.utc)
        return profile, method, slot.astimezone(timezone.utc)

    async def _lock_draft(self, token: str) -> Dict[str, Any]:
        """Read the draft under a row lock, rejecting the states not bookable."""
        if not (token or "").strip():
            raise BusinessLogicException(
                "That booking session has ended. Please start again.",
                error_code=ErrorCode.DRAFT_NOT_FOUND,
                http_status=404,
            )

        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {DRAFT_COLUMNS} FROM booking_drafts WHERE token_hash = %s FOR UPDATE",
                    (hash_token(token.strip()),),
                )
                draft = await cur.fetchone()
            await conn.commit()

        if draft is None:
            raise BusinessLogicException(
                "That booking session has ended. Please start again.",
                error_code=ErrorCode.DRAFT_NOT_FOUND,
                http_status=404,
            )
        if draft["expires_at"] <= datetime.now(timezone.utc):
            raise BusinessLogicException(
                "That booking session has expired. Please start again.",
                error_code=ErrorCode.DRAFT_EXPIRED,
                http_status=400,
            )
        return dict(draft)

    async def _booking_for_draft(self, draft_id: Any) -> Optional[Dict[str, Any]]:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT booking_ref, status, start_utc, end_utc, invitee_timezone,
                           meeting_method, join_url, cancel_url, reschedule_url, lead_id
                    FROM bookings WHERE draft_id = %s
                    """,
                    (draft_id,),
                )
                return await cur.fetchone()

    async def _has_imported_booking(self, invitee_uri: Optional[str]) -> bool:
        """True when the sync imported this invitee as a standalone row."""
        if not invitee_uri:
            return False
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT 1 FROM bookings
                    WHERE invitee_uri = %s AND source = 'calendly_sync' AND draft_id IS NULL
                    """,
                    (invitee_uri,),
                )
                return await cur.fetchone() is not None

    async def _mark_confirming(self, draft_id: Any) -> None:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE booking_drafts
                    SET status = 'confirming', updated_at = now()
                    WHERE id = %s AND status = 'draft'
                    """,
                    (draft_id,),
                )
                updated = cur.rowcount
            await conn.commit()
        if not updated:
            raise BusinessLogicException(
                "We are confirming this booking. Please wait a moment.",
                error_code=ErrorCode.BOOKING_IN_PROGRESS,
                http_status=409,
            )

    async def _release(self, draft_id: Any) -> None:
        """Hand the draft back so the visitor can try again."""
        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        UPDATE booking_drafts
                        SET status = 'draft', updated_at = now()
                        WHERE id = %s AND status = 'confirming'
                        """,
                        (draft_id,),
                    )
                await conn.commit()
        except Exception:  # the visitor sees the original error, not this one
            logger.exception("booking.draft_release_failed: draft=%s", draft_id)

    # -------------------------------------------------------------- Calendly --

    async def _book_in_calendly(
        self,
        draft: Mapping[str, Any],
        profession: refs.Profession,
        method: str,
        slot: datetime,
    ) -> Tuple[Dict[str, Any], Dict[str, Any], bool]:
        """Create the invitee, retrying once without a location if necessary."""
        settings = self._settings()
        location = location_for_method(method, settings)
        name = " ".join(
            part for part in ((draft.get("first_name") or "").strip(), (draft.get("last_name") or "").strip()) if part
        ) or None

        async def create(with_location: bool) -> Dict[str, Any]:
            return await self._calendly().create_invitee(
                start_time=to_iso_z(slot),
                email=draft["email"],
                timezone_name=draft.get("invitee_timezone") or refs.timezone(),
                name=name,
                location=location if with_location else None,
            )

        fallback = False
        try:
            invitee = await create(with_location=True)
        except CalendlyLocationKindError:
            # The event type does not offer that room. The slot matters more.
            logger.warning(
                "booking.location_fallback: method=%s kind=%s",
                method,
                (location or {}).get("kind"),
            )
            invitee = await create(with_location=False)
            fallback = True
        except CalendlyAuthError as exc:
            logger.error("booking.invitee_auth_failed: %s", exc.message)
            raise _unavailable("Online booking is temporarily unavailable. Please call us instead.")
        except CalendlyRateLimitError as exc:
            logger.warning("booking.invitee_rate_limited: %s", exc.message)
            raise _unavailable("Online booking is busy right now. Please try again in a moment.")
        except CalendlyUnavailableError as exc:
            # Timeout or 5xx: we cannot know whether the invitee was created, so
            # the draft stays ``confirming`` and the visitor is told we will call.
            logger.error("booking.invitee_uncertain: %s", exc.message)
            raise _UncertainBooking() from exc
        except CalendlyValidationError as exc:
            logger.error("booking.invitee_rejected: %s", exc.message)
            raise ValidationException(
                "We could not book that time. Please choose another slot.",
                error_code=ErrorCode.INVALID_VALUE,
                field="slot_start",
                details={"provider": exc.error_code},
            )
        except CalendlyError as exc:  # pragma: no cover - last-resort guard
            logger.error("booking.invitee_failed: %s", exc.message)
            raise _unavailable("Online booking is temporarily unavailable. Please call us instead.")

        event_uri = invitee.get("event")
        event: Dict[str, Any] = {}
        if event_uri:
            try:
                event = await self._calendly().get_scheduled_event(event_uri)
            except CalendlyError as exc:
                # Nice to have: the calendar already holds the truth.
                logger.warning("booking.event_enrichment_skipped: %s", exc.message)

        logger.info(
            "booking.invitee_created: draft=%s profession=%s method=%s fallback=%s",
            draft["id"],
            profession.id,
            method,
            fallback,
        )
        return invitee, event, fallback

    def _instants(self, slot: datetime, event: Mapping[str, Any]) -> Tuple[datetime, datetime]:
        """Canonical start/end from Calendly, or the slot plus the event length.

        ``end_utc`` is never ``start + 30`` when Calendly told us otherwise: the
        invitee may have been given a longer or shorter meeting.
        """
        start = _parse_instant(event.get("start_time")) or slot
        end = _parse_instant(event.get("end_time"))
        if end is None or end <= start:
            end = start + timedelta(minutes=max(5, int(self._settings().duration_minutes or 30)))
        return start, end

    # --------------------------------------------------------------- persist --

    async def _persist(
        self,
        *,
        draft: Mapping[str, Any],
        profession: refs.Profession,
        method: str,
        answers: Mapping[str, Any],
        qualification: Mapping[str, Any],
        inquiry: Mapping[str, Any],
        event: Mapping[str, Any],
        start_utc: datetime,
        end_utc: datetime,
        fallback: bool,
        stage: str,
        questions_skipped: bool,
        client_ip: Optional[str],
        user_agent: Optional[str],
        client_location: Optional[GeoLocation] = None,
    ) -> Dict[str, Any]:
        """Write the booking, its answers and its lead, then close the draft.

        The draft is the identity of the booking, so the idempotency key is
        derived from it rather than trusted from the request: a client that sent
        someone else's key could otherwise be answered with someone else's
        appointment.
        """
        idempotency_key = f"draft:{draft['id']}"[:64]
        location = location_for_method(method, self._settings()) or {}
        location_kind = location.get("kind")
        location_value = location.get("location")

        for attempt in range(1, _REF_ATTEMPTS + 1):
            reference = booking_reference(start_utc)
            try:
                return await self._write(
                    draft=draft,
                    profession=profession,
                    method=method,
                    answers=answers,
                    qualification=qualification,
                    inquiry=inquiry,
                    event=event,
                    start_utc=start_utc,
                    end_utc=end_utc,
                    fallback=fallback,
                    stage=stage,
                    questions_skipped=questions_skipped,
                    client_ip=client_ip,
                    user_agent=user_agent,
                    client_location=client_location,
                    reference=reference,
                    idempotency_key=idempotency_key,
                    location_kind=location_kind,
                    location_value=location_value,
                )
            except psycopg_errors.UniqueViolation as exc:
                constraint = getattr(getattr(exc, "diag", None), "constraint_name", None)
                if constraint == "uq_bookings_booking_ref" and attempt < _REF_ATTEMPTS:
                    logger.warning("booking.reference_collision: retrying (%s)", attempt)
                    continue
                if constraint == "uq_bookings_invitee_uri" and attempt < _REF_ATTEMPTS:
                    # The Calendly sync imported this very invitee while we were
                    # writing it: the next attempt adopts that row.
                    if await self._has_imported_booking(inquiry.get("uri")):
                        logger.warning("booking.adopting_imported_invitee: retrying (%s)", attempt)
                        continue
                # The draft is already booked by a concurrent request: answer
                # with that booking rather than a conflict.
                existing = await self._booking_for_draft(draft["id"])
                if existing is not None:
                    return _booking_payload(existing, replay=True)
                raise

        raise _uncertain(draft["id"])  # pragma: no cover - loop always returns or raises

    async def _write(
        self,
        *,
        draft: Mapping[str, Any],
        profession: refs.Profession,
        method: str,
        answers: Mapping[str, Any],
        qualification: Mapping[str, Any],
        inquiry: Mapping[str, Any],
        event: Mapping[str, Any],
        start_utc: datetime,
        end_utc: datetime,
        fallback: bool,
        stage: str,
        questions_skipped: bool,
        client_ip: Optional[str],
        user_agent: Optional[str],
        reference: str,
        idempotency_key: str,
        location_kind: Optional[str],
        location_value: Optional[str],
        client_location: Optional[GeoLocation] = None,
    ) -> Dict[str, Any]:
        event_uri = inquiry.get("event")
        join_url = (event.get("location") or {}).get("join_url")
        rows = questionnaire.answer_rows(profession.id, answers) if answers else []

        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                lead = await resolve_or_create(
                    cur,
                    draft=draft,
                    profession=profession,
                    answers=answers,
                    qualification=qualification,
                    stage=stage,
                    idempotency_key=idempotency_key,
                    client_ip_hash=hash_client_ip(client_ip),
                    user_agent=user_agent,
                    client_location=client_location,
                )

                booking = None
                if event_uri or inquiry.get("uri"):
                    await cur.execute(
                        """
                        SELECT id, source, draft_id FROM bookings
                        WHERE invitee_uri = %s FOR UPDATE
                        """,
                        (inquiry.get("uri"),),
                    )
                    imported = await cur.fetchone()
                    if (
                        imported is not None
                        and imported["source"] == "calendly_sync"
                        and imported["draft_id"] is None
                    ):
                        # The sync imported this very invitee before the confirm
                        # committed; adopt the row instead of failing on the
                        # invitee unique key, upgrading it to a website booking.
                        await cur.execute(
                            """
                            UPDATE bookings
                            SET draft_id = %s, lead_id = %s, provider = 'calendly',
                                meeting_method = %s, profession = %s,
                                start_utc = %s, end_utc = %s,
                                invitee_timezone = %s, event_type_uri = %s,
                                location_kind = %s, location_value = %s,
                                location_fallback = %s, invitee_uri = %s,
                                event_uri = %s, cancel_url = %s,
                                reschedule_url = %s, join_url = %s,
                                status = 'booked', questions_skipped = %s,
                                qualification = %s, idempotency_key = %s,
                                raw_response = %s, source = 'website',
                                cancelled_at = NULL, cancellation_reason = NULL,
                                cancelled_by = NULL, updated_at = now()
                            WHERE id = %s
                            RETURNING id, booking_ref, status, start_utc, end_utc,
                                      invitee_timezone, meeting_method, join_url,
                                      cancel_url, reschedule_url, lead_id
                            """,
                            (
                                draft["id"],
                                lead["lead_id"],
                                method,
                                profession.id,
                                start_utc,
                                end_utc,
                                draft.get("invitee_timezone") or refs.timezone(),
                                self._settings().event_type_uri,
                                location_kind,
                                location_value,
                                fallback,
                                inquiry.get("uri"),
                                event_uri,
                                inquiry.get("cancel_url"),
                                inquiry.get("reschedule_url"),
                                join_url,
                                bool(questions_skipped),
                                Jsonb(qualification),
                                idempotency_key,
                                Jsonb({"invitee": dict(inquiry), "event": dict(event)}),
                                imported["id"],
                            ),
                        )
                        booking = await cur.fetchone()
                        logger.info(
                            "booking.adopted_imported: booking=%s draft=%s",
                            booking["id"],
                            draft["id"],
                        )

                if booking is None:
                    await cur.execute(
                        """
                        INSERT INTO bookings
                            (booking_ref, draft_id, lead_id, provider, meeting_method,
                             profession, start_utc, end_utc, invitee_timezone,
                             event_type_uri, location_kind, location_value,
                             location_fallback, invitee_uri, event_uri, cancel_url,
                             reschedule_url, join_url, status, questions_skipped,
                             qualification, idempotency_key, raw_response)
                        VALUES (%s, %s, %s, 'calendly', %s, %s, %s, %s, %s, %s, %s, %s,
                                %s, %s, %s, %s, %s, %s, 'booked', %s, %s, %s, %s)
                        RETURNING id, booking_ref, status, start_utc, end_utc,
                                  invitee_timezone, meeting_method, join_url, cancel_url,
                                  reschedule_url, lead_id
                        """,
                        (
                            reference,
                            draft["id"],
                            lead["lead_id"],
                            method,
                            profession.id,
                            start_utc,
                            end_utc,
                            draft.get("invitee_timezone") or refs.timezone(),
                            self._settings().event_type_uri,
                            location_kind,
                            location_value,
                            fallback,
                            inquiry.get("uri"),
                            event_uri,
                            inquiry.get("cancel_url"),
                            inquiry.get("reschedule_url"),
                            join_url,
                            bool(questions_skipped),
                            Jsonb(qualification),
                            idempotency_key,
                            Jsonb({"invitee": dict(inquiry), "event": dict(event)}),
                        ),
                    )
                    booking = await cur.fetchone()

                if rows:
                    await cur.executemany(
                        """
                        INSERT INTO booking_question_answers
                            (booking_id, lead_id, question_id, section, question_label,
                             answer_type, answer_values, answer_text, position)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (booking_id, question_id) DO NOTHING
                        """,
                        [
                            (
                                booking["id"],
                                lead["lead_id"],
                                row["question_id"],
                                row["section"],
                                row["question_label"],
                                row["answer_type"],
                                row["answer_values"],
                                row["answer_text"],
                                row["position"],
                            )
                            for row in rows
                        ],
                    )

                await cur.execute(
                    """
                    UPDATE booking_drafts
                    SET status = 'booked', lead_id = %s, updated_at = now()
                    WHERE id = %s
                    """,
                    (lead["lead_id"], draft["id"]),
                )
            await conn.commit()

        # A new appointment changes what the dashboard's follow-up queue and
        # the diary list show, so both caches are invalidated before the
        # response goes out; the staff notification (bell + live diary + email)
        # stays in the background so the visitor's confirmation never waits on
        # the bell queries or the mail API.
        await invalidate_followup_queue()
        await invalidate_crm_lists()
        spawn(
            notify_booking_created(str(booking["id"])),
            name=f"booking-created-{booking['id']}",
        )

        payload = _booking_payload(booking, replay=False)
        payload["questions_skipped"] = bool(questions_skipped)
        return payload

    # ----------------------------------------------------------- staff reads --

    async def list_bookings(
        self,
        *,
        status: Optional[str] = None,
        method: Optional[str] = None,
        profession: Optional[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        lead_id: Optional[str] = None,
        search: Optional[str] = None,
        sort: str = "asc",
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """The diary as staff read it: what is on, for whom, and where.

        ``sort="asc"`` is the upcoming view (soonest first) and ``desc`` the
        past one; ``date_from``/``date_to`` are what select those tabs, so no
        "now" is baked into the query. ``search`` matches a reference, an
        email or the full name in one pass. Pages are cached in Redis under the
        shared CRM list revision (see libs/cache/list_revision).
        """
        where_sql, values = build_booking_filter(
            status=status,
            method=method,
            profession=profession,
            date_from=date_from,
            date_to=date_to,
            lead_id=lead_id,
            search=search,
        )
        direction = "ASC" if str(sort or "asc").lower() == "asc" else "DESC"
        joins = """
            FROM bookings b
            JOIN leads l ON l.id = b.lead_id
            JOIN form_submissions fs ON fs.id = l.submission_id
        """

        revision = await current_revision()
        cache_key: Optional[str] = None
        if revision is not None:
            cache_key = _bookings_cache_key(
                revision=revision,
                status=status,
                method=method,
                profession=profession,
                date_from=date_from,
                date_to=date_to,
                lead_id=lead_id,
                search=search,
                sort=direction,
                page=page,
                page_size=page_size,
            )
            cached = await cache.get_json(cache_key)
            if cached is not None:
                try:
                    # Prove the entry still fits the contract before trusting
                    # it: a deploy that widened the payload must not serve a
                    # shape the current response model rejects.
                    from backend.services.booking.src.api.schemas import (
                        ListBookingsResponse,
                    )

                    ListBookingsResponse(**cached)
                    return cached
                except Exception:  # noqa: BLE001 - stale shape, rebuild
                    logger.warning(
                        "Cache entry %s no longer matches the bookings schema; rebuilding",
                        cache_key,
                    )

        async with get_db_connection(autocommit=True) as conn:
            async with conn.cursor() as cur:
                # ``count(*) OVER()`` rides along with the page: one scan and
                # one round trip instead of a COUNT query and then the page.
                await cur.execute(
                    f"""
                    SELECT {_LIST_COLUMNS}, count(*) OVER() AS total_count
                    {joins}
                    {where_sql}
                    ORDER BY b.start_utc {direction}, b.id {direction}
                    LIMIT %s OFFSET %s
                    """,
                    tuple(values) + (page_size, (page - 1) * page_size),
                )
                rows = await cur.fetchall()

                if rows:
                    total = int(rows[0]["total_count"])
                elif page > 1:
                    # Past the last page the window carries no row to count;
                    # one COUNT answers how many pages exist.
                    await cur.execute(
                        f"SELECT COUNT(*) AS total {joins} {where_sql}",
                        tuple(values),
                    )
                    total_row = await cur.fetchone()
                    total = int(total_row["total"]) if total_row else 0
                else:
                    total = 0

        total_pages = math.ceil(total / page_size) if page_size else 0
        payload: Dict[str, Any] = {
            "items": [_summary(row) for row in rows],
            "meta": {
                "page": page,
                "page_size": page_size,
                "total_items": total,
                "total_pages": total_pages,
                "has_next": page < total_pages,
                "has_prev": page > 1,
            },
        }
        if cache_key:
            try:
                from backend.services.booking.src.api.schemas import (
                    ListBookingsResponse,
                )

                serialisable = ListBookingsResponse(**payload).model_dump(mode="json")
            except Exception:  # noqa: BLE001 - never fail a read on cache concerns
                logger.warning(
                    "Bookings payload failed schema validation; not caching",
                    exc_info=True,
                )
            else:
                await cache.set_json(cache_key, serialisable, LIST_CACHE_TTL_SECONDS)
                payload = serialisable
        return payload

    async def get_booking(self, booking_id: str) -> Dict[str, Any]:
        """One appointment with its answers, for the staff drawer."""
        async with get_db_connection(autocommit=True) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"""
                    SELECT {_DETAIL_COLUMNS}
                    FROM bookings b
                    JOIN leads l ON l.id = b.lead_id
                    JOIN form_submissions fs ON fs.id = l.submission_id
                    WHERE b.id = %s
                    """,
                    (booking_id,),
                )
                row = await cur.fetchone()
                if row is None:
                    raise BusinessLogicException(
                        "That booking does not exist.",
                        error_code=ErrorCode.RESOURCE_NOT_FOUND,
                        details={"booking_id": str(booking_id)},
                    )

                await cur.execute(
                    f"""
                    SELECT {_ANSWER_COLUMNS}
                    FROM booking_question_answers
                    WHERE booking_id = %s
                    ORDER BY section, position, question_id
                    """,
                    (row["id"],),
                )
                answers = await cur.fetchall()

        detail = _summary(row)
        labelled, unanswered = _answer_evidence(
            row["profession"], [_answer(item) for item in answers]
        )
        detail.update(
            {
                "provider": row["provider"],
                "event_type_uri": row["event_type_uri"],
                "location_kind": row["location_kind"],
                "location_value": row["location_value"],
                "location_fallback": bool(row["location_fallback"]),
                "event_uri": row["event_uri"],
                "invitee_uri": row["invitee_uri"],
                "qualification": dict(row["qualification"] or {}),
                "updated_at": row["updated_at"],
                "answers": labelled,
                "unanswered": unanswered,
            }
        )
        return detail


_service: Optional[BookingService] = None


def get_booking_service() -> BookingService:
    """Process-wide instance, so the diary cache is shared with the drafts."""
    global _service
    if _service is None:
        _service = BookingService()
    return _service


__all__ = [
    "BookingService",
    "booking_reference",
    "get_booking_service",
]

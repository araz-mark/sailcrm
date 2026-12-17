"""Calendly ↔ CRM reconciliation (BookCallStrategy.md §6.2).

One service owns every path that mirrors Calendly into ``bookings``:

* **Webhook deliveries** — verified at the edge, stored in the
  ``calendly_webhook_events`` inbox, then applied through :meth:`apply_invitee`.
* **The reconciliation sweep** — :meth:`run_sync` pages Calendly's scheduled
  events and invitees for a window, so meetings booked directly in Calendly,
  cancellations and reschedules are mirrored even when a webhook was missed.
* **Staff cancellation** — :meth:`cancel_booking` cancels in Calendly first and
  only then writes the local row, so staff can never drift from the calendar.
* **Status** — :meth:`sync_status` answers the diary's "last synced" banner.

Importing a meeting that never touched the website resolves or creates a lead
through :func:`resolve_or_create_imported` (``form_key="calendly_meeting"``,
source ``calendly_meeting``, stage ``meeting_booked``). A later wizard confirm
adopts that row instead of failing on the invitee unique key.

A reschedule is two invitees (canceled old, created new) delivered in either
order, so :meth:`_link_reschedule` links the pair whichever arrives first. A row
that is already canceled or rescheduled is never resurrected by a late
``invitee.created`` delivery.

All writes commit before any notification or realtime publish: side effects are
best-effort and must never undo a row that already mirrors Calendly.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Tuple

from psycopg import errors as psycopg_errors
from psycopg.types.json import Jsonb

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import BusinessLogicException, ErrorCode
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.libs.integrations.calendly.client import (
    CalendlyAuthError,
    CalendlyClient,
    CalendlyError,
    CalendlyNotFoundError,
    CalendlyRateLimitError,
)
from backend.services.booking.src.services.availability_service import (
    get_availability_service,
)
from backend.services.booking.src.services.booking_service import (
    booking_reference,
    get_booking_service,
)
from backend.services.booking.src.services.lead_service import (
    DEFAULT_SOURCE_PAGE,
    MEETING_BOOKED_STAGE,
    resolve_or_create_imported,
)
from backend.libs.cache.list_revision import invalidate_crm_lists
from backend.services.forms.src.services.dashboard_service import (
    invalidate_followup_queue,
)
from backend.services.forms.src.services.stage_service import get_stage_service
from backend.services.notifications.src.services.notification_service import (
    notify_booking_cancelled,
    notify_booking_created,
    publish_booking_changed,
)

logger = get_logger(__name__)

# Where a row came from. ``website`` is the server default (the wizard created
# it); ``calendly_sync`` marks rows imported by this service.
SYNC_SOURCE = "calendly_sync"
WEBSITE_SOURCE = "website"

# Webhook deliveries stop being retried after this many failed attempts: the
# row stays as evidence with ``processed_at`` set and ``last_error`` filled.
MAX_WEBHOOK_ATTEMPTS = 5

# The Calendly events this feature subscribes to and processes.
WEBHOOK_EVENTS = ("invitee.created", "invitee.canceled")

_RETRY_AFTER_SHORT = "30"
_RETRY_AFTER_LONG = "60"

_REF_ATTEMPTS = 3

_STATUS_CANCELLED = "cancelled"
_STATUS_RESCHEDULED = "rescheduled"
_STATUS_BOOKED = "booked"


# ============================================================== pure helpers ==


def _as_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _uri_of(value: Any) -> Optional[str]:
    """A Calendly URI from either a bare string or a resource-shaped mapping."""
    if isinstance(value, Mapping):
        return _as_text(value.get("uri"))
    return _as_text(value)


def _parse_instant(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def import_idempotency_key(invitee_uri: str) -> str:
    """Stable key for an imported submission, bounded to the column width.

    57 characters: ``calendly:`` plus 48 hex digits of the invitee URI digest.
    Keyed by the invitee rather than the lead so two meetings by the same person
    never collide on the submission's unique idempotency key.
    """
    digest = hashlib.sha256((invitee_uri or "").encode("utf-8")).hexdigest()[:48]
    return f"calendly:{digest}"


def invitee_name(invitee: Mapping[str, Any]) -> Tuple[str, str]:
    """``(first_name, last_name)`` clipped for ``form_submissions`` columns."""
    first = _as_text(invitee.get("first_name")) or ""
    last = _as_text(invitee.get("last_name")) or ""
    if first or last:
        return first[:100], last[:100]
    full = _as_text(invitee.get("name")) or ""
    if not full:
        return "", ""
    parts = full.split(None, 1)
    first = parts[0]
    last = parts[1] if len(parts) > 1 else ""
    return first[:100], last[:100]


def meeting_method_from_location(location: Mapping[str, Any]) -> str:
    """Map Calendly's location type onto our three meeting methods."""
    raw = (
        _as_text(location.get("type"))
        or _as_text(location.get("kind"))
        or _as_text(location.get("location_type"))
        or ""
    ).lower()
    if "zoom" in raw:
        return "zoom"
    if "teams" in raw:
        return "teams"
    return "phone"


def _canceller(
    canceler_type: Any,
    canceled_by: Any,
    *,
    invitee: Optional[Mapping[str, Any]] = None,
) -> Optional[str]:
    """Who cancelled, in our vocabulary: ``invitee``, ``host`` or ``None``."""
    kind = (str(canceler_type or "")).strip().lower()
    if kind == "invitee":
        return "invitee"
    if kind in ("host", "owner", "admin", "organization"):
        return "host"
    who = (str(canceled_by or "")).strip().lower()
    if not who:
        return None
    if invitee:
        email = (str(invitee.get("email") or "")).strip().lower()
        name = (str(invitee.get("name") or "")).strip().lower()
        first, last = invitee_name(invitee)
        full = " ".join(part for part in (first, last) if part).lower()
        if who in {email, name, full} and who:
            return "invitee"
    return "host"


def event_uri_from_invitee(invitee_uri: Optional[str]) -> Optional[str]:
    """``.../scheduled_events/{uuid}/invitees/{uuid}`` -> the event URI."""
    text = (invitee_uri or "").strip()
    marker = "/invitees/"
    if marker not in text:
        return None
    head = text.split(marker, 1)[0].strip()
    return head or None


@dataclass(frozen=True)
class NormalizedInvitee:
    """A Calendly invitee flattened into the facts ``bookings`` stores."""

    invitee_uri: str
    event_uri: Optional[str]
    event_type_uri: str
    email: str
    first_name: str
    last_name: str
    invitee_timezone: str
    start_utc: datetime
    end_utc: datetime
    meeting_method: str
    location_kind: Optional[str]
    location_value: Optional[str]
    join_url: Optional[str]
    cancel_url: Optional[str]
    reschedule_url: Optional[str]
    status: str
    cancelled_at: Optional[datetime]
    cancellation_reason: Optional[str]
    cancelled_by: Optional[str]
    previous_invitee_uri: Optional[str]
    next_invitee_uri: Optional[str]
    raw_invitee: Dict[str, Any]
    raw_event: Dict[str, Any]


def normalize_invitee(
    invitee: Mapping[str, Any],
    event: Optional[Mapping[str, Any]] = None,
    *,
    default_event_type_uri: Optional[str] = None,
    default_timezone: str = "Europe/London",
    default_duration_minutes: int = 30,
    now: Optional[datetime] = None,
) -> Optional[NormalizedInvitee]:
    """Flatten an invitee (+ its scheduled event) or answer ``None``.

    ``None`` means the payload lacks the facts a booking cannot exist without
    (invitee URI, email, start time, event type). Callers record such a delivery
    as skipped rather than guessing a slot; the next sweep will retry it with
    the enriched event fetched from Calendly.
    """
    if not isinstance(invitee, Mapping):
        return None

    invitee_obj = dict(invitee)
    event_obj: Dict[str, Any]
    if isinstance(event, Mapping) and event:
        event_obj = dict(event)
    elif isinstance(invitee_obj.get("scheduled_event"), Mapping):
        event_obj = dict(invitee_obj["scheduled_event"])
    else:
        event_obj = {}

    invitee_uri = _uri_of(invitee_obj.get("uri"))
    email = (str(invitee_obj.get("email") or "")).strip().lower()
    start_utc = _parse_instant(event_obj.get("start_time"))
    if not invitee_uri or not email or start_utc is None:
        return None

    event_type_uri = (
        _uri_of(event_obj.get("event_type"))
        or _as_text(default_event_type_uri)
        or ""
    )
    if not event_type_uri:
        return None

    event_uri = _uri_of(invitee_obj.get("event")) or _uri_of(event_obj.get("uri"))

    end_utc = _parse_instant(event_obj.get("end_time"))
    if end_utc is None or end_utc <= start_utc:
        minutes = max(5, int(default_duration_minutes or 30))
        end_utc = start_utc + timedelta(minutes=minutes)

    timezone_name = (
        _as_text(invitee_obj.get("timezone"))
        or _as_text(default_timezone)
        or "Europe/London"
    )

    raw_location = event_obj.get("location")
    if raw_location is None:
        raw_location = invitee_obj.get("location")
    if isinstance(raw_location, Mapping):
        location_obj = dict(raw_location)
    elif isinstance(raw_location, str) and raw_location.strip():
        location_obj = {"type": "custom", "location": raw_location.strip()}
    else:
        location_obj = {}

    meeting_method = meeting_method_from_location(location_obj)
    location_kind = _as_text(location_obj.get("type")) or _as_text(location_obj.get("kind"))
    if location_kind:
        location_kind = location_kind.lower()[:60]
    location_value = _as_text(location_obj.get("location"))
    if location_value:
        location_value = location_value[:1000]
    join_url = _as_text(location_obj.get("join_url"))

    invitee_status = (str(invitee_obj.get("status") or "")).strip().lower()
    event_status = (str(event_obj.get("status") or "")).strip().lower()
    invitee_cancel = (
        invitee_obj.get("cancellation")
        if isinstance(invitee_obj.get("cancellation"), Mapping)
        else None
    )
    event_cancel = (
        event_obj.get("cancellation")
        if isinstance(event_obj.get("cancellation"), Mapping)
        else None
    )
    cancellation: Mapping[str, Any] = invitee_cancel or event_cancel or {}
    is_cancelled = (
        invitee_status == "canceled"
        or event_status == "canceled"
        or bool(cancellation)
    )
    rescheduled = bool(invitee_obj.get("rescheduled"))

    status = _STATUS_BOOKED
    cancelled_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None
    cancelled_by: Optional[str] = None
    if is_cancelled:
        status = _STATUS_RESCHEDULED if rescheduled else _STATUS_CANCELLED
        cancelled_at = _parse_instant(cancellation.get("created_at"))
        reason_raw = str(cancellation.get("reason") or "").strip()
        cancellation_reason = reason_raw[:500] or None
        cancelled_by = _canceller(
            cancellation.get("canceler_type"),
            cancellation.get("canceled_by"),
            invitee=invitee_obj,
        )

    previous_invitee_uri = _uri_of(invitee_obj.get("old_invitee"))
    next_invitee_uri = _uri_of(invitee_obj.get("new_invitee"))

    raw_invitee = {
        key: value
        for key, value in invitee_obj.items()
        if key != "scheduled_event"
    }

    return NormalizedInvitee(
        invitee_uri=invitee_uri,
        event_uri=event_uri,
        event_type_uri=event_type_uri,
        email=email,
        first_name=invitee_name(invitee_obj)[0],
        last_name=invitee_name(invitee_obj)[1],
        invitee_timezone=timezone_name,
        start_utc=start_utc,
        end_utc=end_utc,
        meeting_method=meeting_method,
        location_kind=location_kind,
        location_value=location_value,
        join_url=join_url,
        cancel_url=_as_text(invitee_obj.get("cancel_url")),
        reschedule_url=_as_text(invitee_obj.get("reschedule_url")),
        status=status,
        cancelled_at=cancelled_at,
        cancellation_reason=cancellation_reason,
        cancelled_by=cancelled_by,
        previous_invitee_uri=previous_invitee_uri,
        next_invitee_uri=next_invitee_uri,
        raw_invitee=raw_invitee,
        raw_event=event_obj,
    )


# ===================================================================== errors ==


def _sync_unavailable(message: str, *, retry_after: str = _RETRY_AFTER_SHORT) -> BusinessLogicException:
    return BusinessLogicException(
        message,
        error_code=ErrorCode.BOOKING_UNAVAILABLE,
        http_status=503,
        headers={"Retry-After": retry_after},
    )


def _conflict(message: str, *, error_code: ErrorCode = ErrorCode.OPERATION_NOT_ALLOWED) -> BusinessLogicException:
    return BusinessLogicException(message, error_code=error_code, http_status=409)


def _not_found(booking_id: str) -> BusinessLogicException:
    return BusinessLogicException(
        "That booking does not exist.",
        error_code=ErrorCode.RESOURCE_NOT_FOUND,
        details={"booking_id": str(booking_id)},
    )


def _from_calendly_error(exc: CalendlyError) -> BusinessLogicException:
    """Turn a read failure during the sweep into the staff-facing envelope."""
    if isinstance(exc, CalendlyRateLimitError):
        logger.warning("calendly.sync_rate_limited: %s", exc.message)
        return _sync_unavailable(
            "Calendly is busy right now. Please try again shortly.",
            retry_after=_RETRY_AFTER_LONG,
        )
    if isinstance(exc, CalendlyAuthError):
        logger.error("calendly.sync_auth_failed: %s", exc.message)
        return _sync_unavailable("Calendly rejected the stored credentials.")
    logger.warning("calendly.sync_unavailable: %s", exc.message)
    return _sync_unavailable("Calendly is unavailable right now. Please try again.")


# ==================================================================== service ==


class CalendlySyncService:
    """Mirrors Calendly appointments, cancellations and reschedules into the CRM."""

    def __init__(self, *, calendar: Optional[CalendlyClient] = None) -> None:
        self._calendar = calendar
        self._sync_lock = asyncio.Lock()

    # -------------------------------------------------------------- plumbing --

    def _calendly(self) -> CalendlyClient:
        if self._calendar is None:
            self._calendar = CalendlyClient()
        return self._calendar

    def _settings(self):
        return get_config().calendly

    # -------------------------------------------------------- apply one invitee --

    async def apply_invitee(
        self,
        invitee: Mapping[str, Any],
        *,
        event: Optional[Mapping[str, Any]] = None,
        notify: bool = False,
    ) -> Dict[str, Any]:
        """Mirror one Calendly invitee (created or canceled) into ``bookings``.

        ``notify=True`` is for webhook-driven deliveries: a new appointment
        rings the staff bell, and a booked→cancelled transition sends the
        cancellation notification. The reconciliation sweep passes ``notify=False``
        so replaying history only refreshes open screens.
        """
        invitee_copy: Dict[str, Any] = dict(invitee or {})
        event_copy: Optional[Dict[str, Any]]
        if isinstance(event, Mapping) and event:
            event_copy = dict(event)
        elif isinstance(invitee_copy.get("scheduled_event"), Mapping):
            event_copy = dict(invitee_copy["scheduled_event"])
        else:
            event_copy = None

        # A webhook body usually carries the nested scheduled_event; when a
        # field we need is missing, fetch the canonical event once.
        needs_event = (
            not event_copy
            or not event_copy.get("start_time")
            or not event_copy.get("event_type")
        )
        if needs_event:
            event_uri = _uri_of(invitee_copy.get("event")) or (
                _uri_of(event_copy.get("uri")) if event_copy else None
            )
            if event_uri:
                try:
                    fetched = await self._calendly().get_scheduled_event(event_uri)
                    event_copy = {**fetched, **(event_copy or {})}
                except CalendlyError as exc:
                    logger.warning(
                        "calendly.sync_event_enrichment_skipped: uri=%s reason=%s",
                        event_uri,
                        exc.message,
                    )

        settings = self._settings()
        normalized = normalize_invitee(
            invitee_copy,
            event_copy,
            default_event_type_uri=settings.event_type_uri,
            default_timezone=settings.timezone or "Europe/London",
            default_duration_minutes=int(settings.duration_minutes or 30),
        )
        if normalized is None:
            logger.warning(
                "calendly.sync_invitee_skipped: uri=%s",
                _uri_of(invitee_copy.get("uri")),
            )
            return {"action": "skipped", "reason": "incomplete"}

        stage = await get_stage_service().resolve_stage(MEETING_BOOKED_STAGE)

        result: Optional[Dict[str, Any]] = None
        for attempt in range(1, _REF_ATTEMPTS + 1):
            reference = booking_reference(normalized.start_utc)
            try:
                result = await self._apply_in_transaction(
                    normalized=normalized,
                    stage=stage,
                    reference=reference,
                )
                break
            except psycopg_errors.UniqueViolation as exc:
                constraint = getattr(getattr(exc, "diag", None), "constraint_name", None)
                if constraint == "uq_bookings_booking_ref" and attempt < _REF_ATTEMPTS:
                    logger.warning("calendly.sync_reference_collision: retrying (%s)", attempt)
                    continue
                if constraint == "uq_bookings_invitee_uri" and attempt == 1:
                    # A concurrent writer created/removed the row between our
                    # lookup and insert; the second pass sees the committed row.
                    logger.warning("calendly.sync_invitee_race: retrying (%s)", attempt)
                    continue
                raise

        if result is None:  # pragma: no cover - loop always returns or raises
            return {"action": "skipped", "reason": "incomplete"}

        action = result.get("action")
        booking_id = result.get("booking_id")
        changes = list(result.get("changes") or [])
        if action in ("created", "updated") and booking_id:
            if action == "created":
                if (
                    notify
                    and result.get("status") == _STATUS_BOOKED
                    and normalized.status == _STATUS_BOOKED
                ):
                    await notify_booking_created(booking_id)
                else:
                    await publish_booking_changed(booking_id, changes=["created"])
            elif (
                notify
                and result.get("previous_status") == _STATUS_BOOKED
                and result.get("status") == _STATUS_CANCELLED
            ):
                await notify_booking_cancelled(
                    booking_id,
                    by=normalized.cancelled_by,
                    reason=normalized.cancellation_reason,
                )
            else:
                await publish_booking_changed(booking_id, changes=changes)

            if action == "created" or any(
                name in changes for name in ("start_utc", "end_utc", "status")
            ):
                get_availability_service().invalidate()
                await invalidate_followup_queue()
                await invalidate_crm_lists()

        return result

    async def apply_invitee_created(
        self,
        invitee: Mapping[str, Any],
        *,
        event: Optional[Mapping[str, Any]] = None,
        notify: bool = False,
    ) -> Dict[str, Any]:
        return await self.apply_invitee(invitee, event=event, notify=notify)

    async def apply_invitee_canceled(
        self,
        invitee: Mapping[str, Any],
        *,
        event: Optional[Mapping[str, Any]] = None,
        notify: bool = False,
    ) -> Dict[str, Any]:
        data = dict(invitee or {})
        # The canceled payload describes the invitee as it was, so force the
        # status the event type promises and let normalization read the rest.
        data["status"] = "canceled"
        return await self.apply_invitee(data, event=event, notify=notify)

    # ------------------------------------------------------------ persistence --

    async def _apply_in_transaction(
        self,
        *,
        normalized: NormalizedInvitee,
        stage: str,
        reference: str,
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT pg_advisory_xact_lock(hashtext('calendly_sync_invitee'), hashtext(%s))",
                    (normalized.invitee_uri,),
                )
                await cur.execute(
                    """
                    SELECT id, booking_ref, source, status, meeting_method,
                           invitee_timezone, event_type_uri, location_kind,
                           location_value, start_utc, end_utc, event_uri,
                           invitee_uri, cancel_url, reschedule_url, join_url,
                           cancelled_at, cancellation_reason, cancelled_by,
                           previous_invitee_uri, next_invitee_uri, lead_id
                    FROM bookings
                    WHERE invitee_uri = %s
                    FOR UPDATE
                    """,
                    (normalized.invitee_uri,),
                )
                existing = await cur.fetchone()

                if existing is not None:
                    result = await self._update_existing(
                        cur,
                        dict(existing),
                        normalized,
                        now=now,
                    )
                    await self._link_reschedule(
                        cur,
                        booking_id=existing["id"],
                        invitee_uri=normalized.invitee_uri,
                        previous_invitee_uri=normalized.previous_invitee_uri,
                        next_invitee_uri=normalized.next_invitee_uri,
                    )
                    await conn.commit()
                    return result

                terminal = normalized.status in (_STATUS_CANCELLED, _STATUS_RESCHEDULED)
                cancelled_at = (
                    (normalized.cancelled_at or now) if terminal else None
                )
                lead = await resolve_or_create_imported(
                    cur,
                    email=normalized.email,
                    first_name=normalized.first_name,
                    last_name=normalized.last_name,
                    telephone=None,
                    stage=stage,
                    idempotency_key=import_idempotency_key(normalized.invitee_uri),
                    invitee=normalized.raw_invitee,
                    event=normalized.raw_event,
                    meeting_method=normalized.meeting_method,
                    start_utc=normalized.start_utc,
                    end_utc=normalized.end_utc,
                    invitee_timezone=normalized.invitee_timezone,
                    source_page=DEFAULT_SOURCE_PAGE,
                )

                await cur.execute(
                    """
                    INSERT INTO bookings
                        (booking_ref, lead_id, provider, meeting_method,
                         start_utc, end_utc, invitee_timezone, event_type_uri,
                         location_kind, location_value, location_fallback,
                         invitee_uri, event_uri, cancel_url, reschedule_url,
                         join_url, status, questions_skipped, qualification,
                         idempotency_key, raw_response, source, cancelled_at,
                         cancellation_reason, cancelled_by, last_synced_at,
                         previous_invitee_uri, next_invitee_uri)
                    VALUES (%s, %s, 'calendly', %s, %s, %s, %s, %s, %s, %s,
                            false, %s, %s, %s, %s, %s, %s, true,
                            '{}'::jsonb, %s, %s, %s, %s, %s, %s, now(),
                            %s, %s)
                    RETURNING id
                    """,
                    (
                        reference,
                        lead["lead_id"],
                        normalized.meeting_method,
                        normalized.start_utc,
                        normalized.end_utc,
                        normalized.invitee_timezone,
                        normalized.event_type_uri,
                        normalized.location_kind,
                        normalized.location_value,
                        normalized.invitee_uri,
                        normalized.event_uri,
                        normalized.cancel_url,
                        normalized.reschedule_url,
                        normalized.join_url,
                        normalized.status,
                        import_idempotency_key(normalized.invitee_uri),
                        Jsonb(
                            {
                                "invitee": normalized.raw_invitee,
                                "event": normalized.raw_event,
                            }
                        ),
                        SYNC_SOURCE,
                        cancelled_at,
                        normalized.cancellation_reason if terminal else None,
                        normalized.cancelled_by if terminal else None,
                        normalized.previous_invitee_uri,
                        normalized.next_invitee_uri,
                    ),
                )
                created = await cur.fetchone()
                booking_id = created["id"]

                await self._link_reschedule(
                    cur,
                    booking_id=booking_id,
                    invitee_uri=normalized.invitee_uri,
                    previous_invitee_uri=normalized.previous_invitee_uri,
                    next_invitee_uri=normalized.next_invitee_uri,
                )
            await conn.commit()

        logger.info(
            "calendly.sync_booking_created: booking=%s status=%s lead=%s",
            booking_id,
            normalized.status,
            lead["lead_id"],
        )
        return {
            "action": "created",
            "booking_id": str(booking_id),
            "changes": ["created"],
            "previous_status": None,
            "status": normalized.status,
        }

    async def _update_existing(
        self,
        cur: Any,
        existing: Dict[str, Any],
        normalized: NormalizedInvitee,
        *,
        now: datetime,
    ) -> Dict[str, Any]:
        """Apply a delivery to an existing row without clobbering wizard facts.

        A row the website wizard created (``source='website'``) keeps its
        profession, lead, draft, answers and questionnaire evidence. Calendly
        owns the schedule and lifecycle, so only those columns are written —
        including cancelled/rescheduled state mirrored from the calendar.
        """
        booking_id = existing["id"]
        website_row = (existing.get("source") or WEBSITE_SOURCE) == WEBSITE_SOURCE
        existing_status = existing.get("status") or _STATUS_BOOKED

        target_status = normalized.status
        if existing_status in (_STATUS_CANCELLED, _STATUS_RESCHEDULED):
            # Never resurrect a finished appointment from a late delivery.
            if target_status == _STATUS_BOOKED:
                target_status = existing_status
            elif existing_status == _STATUS_RESCHEDULED and target_status == _STATUS_CANCELLED:
                target_status = existing_status

        terminal = target_status in (_STATUS_CANCELLED, _STATUS_RESCHEDULED)
        if terminal:
            cancelled_at = (
                normalized.cancelled_at
                or existing.get("cancelled_at")
                or now
            )
            cancellation_reason = (
                normalized.cancellation_reason
                if normalized.cancellation_reason is not None
                else existing.get("cancellation_reason")
            )
            cancelled_by = normalized.cancelled_by or existing.get("cancelled_by")
        else:
            cancelled_at = existing.get("cancelled_at")
            cancellation_reason = existing.get("cancellation_reason")
            cancelled_by = existing.get("cancelled_by")

        desired: Dict[str, Any] = {
            "start_utc": normalized.start_utc,
            "end_utc": normalized.end_utc,
            "event_uri": normalized.event_uri or existing.get("event_uri"),
            "join_url": normalized.join_url or existing.get("join_url"),
            "cancel_url": normalized.cancel_url or existing.get("cancel_url"),
            "reschedule_url": normalized.reschedule_url or existing.get("reschedule_url"),
            "status": target_status,
            "cancelled_at": cancelled_at,
            "cancellation_reason": cancellation_reason,
            "cancelled_by": cancelled_by,
            "previous_invitee_uri": (
                normalized.previous_invitee_uri
                or existing.get("previous_invitee_uri")
            ),
            "next_invitee_uri": (
                normalized.next_invitee_uri
                or existing.get("next_invitee_uri")
            ),
        }
        if not website_row:
            desired.update(
                {
                    "event_type_uri": normalized.event_type_uri,
                    "invitee_timezone": normalized.invitee_timezone,
                    "meeting_method": normalized.meeting_method,
                    "location_kind": normalized.location_kind
                    or existing.get("location_kind"),
                    "location_value": normalized.location_value
                    or existing.get("location_value"),
                }
            )

        tracked = (
            "status",
            "start_utc",
            "end_utc",
            "join_url",
            "cancel_url",
            "reschedule_url",
            "event_uri",
            "cancelled_at",
            "cancellation_reason",
            "cancelled_by",
        ) + (
            ()
            if website_row
            else ("meeting_method", "invitee_timezone", "location_kind", "location_value", "event_type_uri")
        )
        changes = [name for name in tracked if desired.get(name) != existing.get(name)]

        if not changes:
            await cur.execute(
                "UPDATE bookings SET last_synced_at = now() WHERE id = %s",
                (booking_id,),
            )
            return {
                "action": "unchanged",
                "booking_id": str(booking_id),
                "changes": [],
                "previous_status": existing_status,
                "status": target_status,
            }

        columns = list(desired.keys())
        assignments = ", ".join(f"{name} = %s" for name in columns)
        await cur.execute(
            f"""
            UPDATE bookings
            SET {assignments},
                raw_response = %s,
                last_synced_at = now(),
                updated_at = now()
            WHERE id = %s
            """,
            tuple(desired[name] for name in columns)
            + (
                Jsonb(
                    {
                        "invitee": normalized.raw_invitee,
                        "event": normalized.raw_event,
                    }
                ),
                booking_id,
            ),
        )
        logger.info(
            "calendly.sync_booking_updated: booking=%s changes=%s status=%s",
            booking_id,
            changes,
            target_status,
        )
        return {
            "action": "updated",
            "booking_id": str(booking_id),
            "changes": changes,
            "previous_status": existing_status,
            "status": target_status,
        }

    async def _link_reschedule(
        self,
        cur: Any,
        *,
        booking_id: Any,
        invitee_uri: str,
        previous_invitee_uri: Optional[str],
        next_invitee_uri: Optional[str],
    ) -> None:
        """Link the old and new invitees of a reschedule, in either arrival order."""
        if previous_invitee_uri:
            await cur.execute(
                """
                SELECT id FROM bookings
                WHERE id <> %s
                  AND (invitee_uri = %s OR next_invitee_uri = %s)
                ORDER BY created_at ASC
                LIMIT 1
                """,
                (booking_id, previous_invitee_uri, invitee_uri),
            )
            old_row = await cur.fetchone()
            if old_row is not None:
                old_id = old_row["id"]
                await cur.execute(
                    """
                    UPDATE bookings
                    SET rescheduled_to_id = %s,
                        next_invitee_uri = COALESCE(next_invitee_uri, %s),
                        status = CASE WHEN status = 'booked' THEN 'rescheduled' ELSE status END,
                        cancelled_at = CASE
                            WHEN status = 'booked' AND cancelled_at IS NULL THEN now()
                            ELSE cancelled_at
                        END,
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (booking_id, invitee_uri, old_id),
                )
                await cur.execute(
                    """
                    UPDATE bookings
                    SET rescheduled_from_id = COALESCE(rescheduled_from_id, %s),
                        previous_invitee_uri = COALESCE(previous_invitee_uri, %s),
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (old_id, previous_invitee_uri, booking_id),
                )

        if next_invitee_uri:
            await cur.execute(
                """
                SELECT id FROM bookings
                WHERE id <> %s
                  AND (invitee_uri = %s OR previous_invitee_uri = %s)
                ORDER BY created_at ASC
                LIMIT 1
                """,
                (booking_id, next_invitee_uri, invitee_uri),
            )
            new_row = await cur.fetchone()
            if new_row is not None:
                new_id = new_row["id"]
                await cur.execute(
                    """
                    UPDATE bookings
                    SET rescheduled_from_id = COALESCE(rescheduled_from_id, %s),
                        previous_invitee_uri = COALESCE(previous_invitee_uri, %s),
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (booking_id, invitee_uri, new_id),
                )
                await cur.execute(
                    """
                    UPDATE bookings
                    SET rescheduled_to_id = COALESCE(rescheduled_to_id, %s),
                        next_invitee_uri = COALESCE(next_invitee_uri, %s),
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (new_id, next_invitee_uri, booking_id),
                )

    # ----------------------------------------------------------- webhook inbox --

    async def store_webhook_event(
        self,
        event_type: str,
        payload: Mapping[str, Any],
    ) -> Optional[str]:
        """Store a verified delivery; ``None`` when it is a duplicate.

        Deduplicated on ``(event_type, payload.uri)`` so a Calendly retry is
        acknowledged and ignored rather than applied twice.
        """
        body = dict(payload or {})
        invitee_uri = _uri_of(body.get("uri"))
        nested_event = body.get("scheduled_event")
        event_uri = _uri_of(body.get("event")) or (
            _uri_of(nested_event) if isinstance(nested_event, Mapping) else None
        )
        identity = invitee_uri or event_uri
        if not identity:
            canonical = json.dumps(
                body, sort_keys=True, separators=(",", ":"), default=str
            )
            identity = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        dedupe_key = f"{event_type}:{identity}"

        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO calendly_webhook_events
                        (event_type, dedupe_key, invitee_uri, event_uri, payload)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (dedupe_key) DO NOTHING
                    RETURNING id
                    """,
                    (
                        event_type,
                        dedupe_key,
                        invitee_uri,
                        event_uri,
                        Jsonb(body),
                    ),
                )
                row = await cur.fetchone()
            await conn.commit()

        if row is None:
            logger.info("calendly.webhook_duplicate: key=%s", dedupe_key)
            return None
        event_id = str(row["id"])
        logger.info(
            "calendly.webhook_stored: id=%s event=%s invitee=%s",
            event_id,
            event_type,
            invitee_uri,
        )
        return event_id

    async def process_pending_webhook_events(self, *, limit: int = 50) -> int:
        """Apply unprocessed inbox rows in arrival order. Returns successes."""
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, event_type, payload
                    FROM calendly_webhook_events
                    WHERE processed_at IS NULL
                    ORDER BY received_at ASC
                    LIMIT %s
                    """,
                    (max(1, int(limit)),),
                )
                pending = await cur.fetchall()

        processed = 0
        for row in pending:
            event_type = row["event_type"]
            payload = dict(row["payload"] or {})
            try:
                if event_type == "invitee.created":
                    await self.apply_invitee_created(payload, notify=True)
                elif event_type == "invitee.canceled":
                    await self.apply_invitee_canceled(payload, notify=True)
                # Unknown events are marked processed as a no-op.
                await self._mark_webhook_processed(row["id"])
                processed += 1
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "calendly.webhook_apply_failed: id=%s event=%s",
                    row["id"],
                    event_type,
                )
                await self._mark_webhook_failed(row["id"], exc)
        return processed

    async def _mark_webhook_processed(self, event_id: Any) -> None:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE calendly_webhook_events
                    SET processed_at = now(), last_error = NULL,
                        attempts = attempts + 1
                    WHERE id = %s
                    """,
                    (event_id,),
                )
            await conn.commit()

    async def _mark_webhook_failed(self, event_id: Any, exc: BaseException) -> None:
        detail = f"{type(exc).__name__}: {exc}"[:2000]
        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        UPDATE calendly_webhook_events
                        SET attempts = attempts + 1,
                            last_error = %s,
                            processed_at = CASE
                                WHEN attempts + 1 >= %s THEN now()
                                ELSE processed_at
                            END
                        WHERE id = %s
                        """,
                        (detail, MAX_WEBHOOK_ATTEMPTS, event_id),
                    )
                await conn.commit()
        except Exception:  # noqa: BLE001 - never hide the apply failure
            logger.exception("calendly.webhook_mark_failed_error: id=%s", event_id)

    # ------------------------------------------------------------- sync sweep --

    async def run_sync(
        self,
        *,
        past_days: Optional[int] = None,
        future_days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Reconcile a window of Calendly events and invitees into ``bookings``."""
        settings = self._settings()
        if not settings.is_sync_ready:
            raise _sync_unavailable("Calendly sync is not configured.")
        if self._sync_lock.locked():
            raise _conflict(
                "A Calendly sync is already running.",
                error_code=ErrorCode.BOOKING_IN_PROGRESS,
            )

        async with self._sync_lock:
            pending_processed = await self.process_pending_webhook_events(limit=200)

            now = datetime.now(timezone.utc)
            past = max(0, int(past_days if past_days is not None else settings.sync_past_days))
            future = max(
                0, int(future_days if future_days is not None else settings.sync_future_days)
            )
            window_start = now - timedelta(days=past)
            window_end = now + timedelta(days=future)

            counts = {
                "imported": 0,
                "updated": 0,
                "cancelled": 0,
                "rescheduled": 0,
                "unchanged": 0,
                "skipped": 0,
            }
            scanned_events = 0
            scanned_invitees = 0
            seen_invitees: set[str] = set()

            try:
                events = await self._list_events_window(window_start, window_end)
            except CalendlyError as exc:
                raise _from_calendly_error(exc) from exc

            for event in events:
                event_uri = _uri_of(event.get("uri"))
                if not event_uri:
                    continue
                scanned_events += 1
                try:
                    invitees = await self._list_invitees_for_event(event_uri)
                except CalendlyNotFoundError:
                    logger.warning("calendly.sync_event_vanished: uri=%s", event_uri)
                    continue
                except CalendlyError as exc:
                    logger.warning(
                        "calendly.sync_invitees_failed: uri=%s reason=%s",
                        event_uri,
                        exc.message,
                    )
                    continue

                for invitee in invitees:
                    invitee_uri = _uri_of(invitee.get("uri"))
                    if invitee_uri and invitee_uri in seen_invitees:
                        continue
                    if invitee_uri:
                        seen_invitees.add(invitee_uri)
                    scanned_invitees += 1
                    try:
                        result = await self.apply_invitee(
                            invitee,
                            event=event,
                            notify=False,
                        )
                    except Exception:  # noqa: BLE001 - one bad row must not stop the sweep
                        logger.exception(
                            "calendly.sync_invitee_failed: invitee=%s",
                            invitee_uri,
                        )
                        continue

                    action = result.get("action")
                    if action == "skipped":
                        counts["skipped"] += 1
                    elif action == "unchanged":
                        counts["unchanged"] += 1
                    elif action == "created":
                        counts["imported"] += 1
                    elif action == "updated":
                        previous = result.get("previous_status")
                        target = result.get("status")
                        if previous != target and target == _STATUS_CANCELLED:
                            counts["cancelled"] += 1
                        elif previous != target and target == _STATUS_RESCHEDULED:
                            counts["rescheduled"] += 1
                        else:
                            counts["updated"] += 1

        logger.info(
            "calendly.sync_complete: events=%s invitees=%s counts=%s pending_webhooks=%s",
            scanned_events,
            scanned_invitees,
            counts,
            pending_processed,
        )
        return {
            **counts,
            "scanned_events": scanned_events,
            "scanned_invitees": scanned_invitees,
            "pending_webhooks": pending_processed,
            "last_synced_at": now,
        }

    async def _list_events_window(
        self,
        window_start: datetime,
        window_end: datetime,
    ) -> List[Dict[str, Any]]:
        found: Dict[str, Dict[str, Any]] = {}
        for status in ("active", "canceled"):
            seen_tokens: set[str] = set()
            page_token: Optional[str] = None
            while True:
                envelope = await self._calendly().list_scheduled_events(
                    status=status,
                    min_start_time=window_start,
                    max_start_time=window_end,
                    count=100,
                    page_token=page_token,
                )
                for item in envelope.get("collection") or []:
                    uri = _uri_of(item.get("uri"))
                    if uri:
                        found[uri] = dict(item)
                next_token = str(
                    ((envelope.get("pagination") or {}).get("next_page_token")) or ""
                ).strip()
                if not next_token or next_token in seen_tokens:
                    break
                seen_tokens.add(next_token)
                page_token = next_token
        return list(found.values())

    async def _list_invitees_for_event(self, event_uri: str) -> List[Dict[str, Any]]:
        invitees: List[Dict[str, Any]] = []
        seen_tokens: set[str] = set()
        page_token: Optional[str] = None
        while True:
            envelope = await self._calendly().list_event_invitees(
                event_uri,
                count=100,
                page_token=page_token,
            )
            for item in envelope.get("collection") or []:
                if isinstance(item, Mapping):
                    invitees.append(dict(item))
            next_token = str(
                ((envelope.get("pagination") or {}).get("next_page_token")) or ""
            ).strip()
            if not next_token or next_token in seen_tokens:
                break
            seen_tokens.add(next_token)
            page_token = next_token
        return invitees

    # ----------------------------------------------------------------- status --

    async def sync_status(self) -> Dict[str, Any]:
        """What the diary banner needs: configuration, last sweep, inbox depth."""
        settings = self._settings()
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT MAX(last_synced_at) AS last_synced_at FROM bookings")
                bookings_row = await cur.fetchone()
                await cur.execute(
                    """
                    SELECT COUNT(*) FILTER (WHERE processed_at IS NULL) AS pending,
                           MAX(processed_at) AS last_processed
                    FROM calendly_webhook_events
                    """
                )
                events_row = await cur.fetchone()

        return {
            "configured": bool(settings.is_ready),
            "sync_configured": bool(settings.is_sync_ready),
            "sync_enabled": bool(settings.sync_enabled),
            "webhook_configured": bool(settings.is_webhook_ready),
            "last_synced_at": bookings_row["last_synced_at"] if bookings_row else None,
            "last_webhook_at": events_row["last_processed"] if events_row else None,
            "pending_webhooks": int(events_row["pending"] or 0) if events_row else 0,
        }

    # --------------------------------------------------------- staff cancellation --

    async def cancel_booking(
        self,
        booking_id: str,
        *,
        reason: Optional[str] = None,
        actor_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Cancel an appointment in Calendly, then mirror it locally."""
        row = await self._load_for_cancellation(booking_id)
        if row is None:
            raise _not_found(str(booking_id))

        if row["status"] == _STATUS_CANCELLED:
            return await get_booking_service().get_booking(str(row["id"]))

        if row["status"] != _STATUS_BOOKED:
            raise _conflict(
                "This appointment is no longer active and cannot be cancelled."
            )

        start = row.get("start_utc")
        if isinstance(start, datetime) and start <= datetime.now(timezone.utc):
            raise _conflict(
                "This appointment has already taken place and cannot be cancelled."
            )

        event_uri = _as_text(row.get("event_uri")) or event_uri_from_invitee(
            row.get("invitee_uri")
        )
        if not event_uri:
            raise _conflict(
                "This appointment is not linked to a Calendly event, so it cannot be cancelled here."
            )

        cleaned_reason = (reason or "").strip()[:500] or None
        try:
            cancellation = await self._calendly().cancel_scheduled_event(
                event_uri,
                reason=cleaned_reason,
            )
        except CalendlyNotFoundError:
            raise _conflict(
                "That appointment no longer exists in Calendly. Refresh the diary to see its current state."
            )
        except CalendlyAuthError as exc:
            haystack = f"{exc.title or ''} {exc.message or ''}".lower()
            if exc.status_code == 403 and "already cancel" in haystack:
                # Already cancelled in Calendly: mirror it without a second
                # notification, since the webhook either already sent one or is
                # about to.
                await self._store_staff_cancellation(
                    booking_id=row["id"],
                    cancelled_at=datetime.now(timezone.utc),
                    reason=cleaned_reason or "Cancelled in Calendly",
                    cancelled_by="host",
                    actor_id=actor_id,
                    notify=False,
                )
                return await get_booking_service().get_booking(str(row["id"]))
            if exc.status_code == 403 and "past" in haystack:
                raise _conflict(
                    "This appointment has already taken place and cannot be cancelled."
                )
            if exc.status_code == 403:
                raise BusinessLogicException(
                    "Your Calendly account cannot cancel this appointment.",
                    error_code=ErrorCode.INSUFFICIENT_PERMISSIONS,
                    http_status=403,
                )
            logger.error("calendly.cancel_auth_failed: %s", exc.message)
            raise _sync_unavailable("Calendly rejected the stored credentials.")
        except CalendlyRateLimitError as exc:
            logger.warning("calendly.cancel_rate_limited: %s", exc.message)
            raise _sync_unavailable(
                "Calendly is busy right now. Please try again shortly.",
                retry_after=_RETRY_AFTER_LONG,
            )
        except CalendlyError as exc:
            logger.warning("calendly.cancel_unavailable: %s", exc.message)
            raise _sync_unavailable("Calendly is unavailable right now. Please try again.")

        cancelled_at = _parse_instant(
            (cancellation or {}).get("created_at")
        ) or datetime.now(timezone.utc)
        provider_reason = str((cancellation or {}).get("reason") or "").strip()[:500]
        await self._store_staff_cancellation(
            booking_id=row["id"],
            cancelled_at=cancelled_at,
            reason=provider_reason or cleaned_reason,
            cancelled_by="staff",
            actor_id=actor_id,
            notify=True,
        )
        return await get_booking_service().get_booking(str(row["id"]))

    async def _load_for_cancellation(self, booking_id: str) -> Optional[Dict[str, Any]]:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, booking_ref, status, start_utc, event_uri,
                           invitee_uri, event_type_uri
                    FROM bookings
                    WHERE id = %s
                    """,
                    (str(booking_id),),
                )
                row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def _store_staff_cancellation(
        self,
        *,
        booking_id: Any,
        cancelled_at: datetime,
        reason: Optional[str],
        cancelled_by: str,
        actor_id: Optional[str],
        notify: bool,
    ) -> None:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE bookings
                    SET status = 'cancelled',
                        cancelled_at = %s,
                        cancellation_reason = %s,
                        cancelled_by = %s,
                        last_synced_at = now(),
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (cancelled_at, reason, cancelled_by, booking_id),
                )
            await conn.commit()

        get_availability_service().invalidate()
        await invalidate_followup_queue()
        await invalidate_crm_lists()
        if notify:
            await notify_booking_cancelled(
                str(booking_id),
                by=cancelled_by,
                reason=reason,
                actor_id=actor_id,
            )
        else:
            await publish_booking_changed(
                str(booking_id),
                changes=["status"],
                actor_id=actor_id,
            )


_service: Optional[CalendlySyncService] = None


def get_calendly_sync_service() -> CalendlySyncService:
    """Process-wide instance, matching the other booking services."""
    global _service
    if _service is None:
        _service = CalendlySyncService()
    return _service


__all__ = [
    "CalendlySyncService",
    "MAX_WEBHOOK_ATTEMPTS",
    "NormalizedInvitee",
    "SYNC_SOURCE",
    "WEBHOOK_EVENTS",
    "WEBSITE_SOURCE",
    "event_uri_from_invitee",
    "get_calendly_sync_service",
    "import_idempotency_key",
    "invitee_name",
    "meeting_method_from_location",
    "normalize_invitee",
]

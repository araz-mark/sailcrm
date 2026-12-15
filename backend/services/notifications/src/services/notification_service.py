"""Staff notifications: the durable bell feed, its reads, and its live push.

Writers (lead intake, lead update, booking confirm) call one of the ``notify_*``
helpers *after* their own transaction commits. Each helper is deliberately
self-contained — it opens its own connection, resolves the recipients, stores
one row per recipient and publishes one realtime event — because a notification
must never be able to fail, delay or roll back the write it describes.

Reads are per-recipient. Every staff role may see its own bell; there is no
cross-user read, which is why the routers never accept a ``recipient_id``.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from backend.libs.contracts.models.notification import (
    NOTIFICATION_PUBLIC_COLUMNS,
    NotificationKind,
    serialize_notification,
)
from backend.libs.db.connection import get_db_connection
from backend.libs.realtime.events import EventType, build_event
from backend.libs.realtime.publisher import publish_staff_event
from backend.services.notifications.src.services.email_service import (
    send_booking_created_emails,
    send_lead_created_emails,
)

logger = logging.getLogger(__name__)

# Who hears about new work: the roles that can actually act on a lead. The
# viewer account can read the pipeline, so it receives refresh events only.
NOTIFY_ROLES = ("admin", "editor")
READER_ROLES = ("admin", "editor", "viewer")

# CRM routes the bell opens. There is no per-lead route, so a lead notification
# lands on the list it belongs to.
LEADS_PATH = "/leads"
BOOKINGS_PATH = "/bookings"

DEFAULT_LIMIT = 20
MAX_LIMIT = 100

try:  # Europe/London is what every public time on the site is quoted in.
    _DISPLAY_ZONE = ZoneInfo("Europe/London")
except Exception:  # pragma: no cover - a container without tzdata still serves
    _DISPLAY_ZONE = timezone.utc


# --------------------------------------------------------------- reads -------


async def list_notifications(
    recipient_id: str,
    *,
    limit: int = DEFAULT_LIMIT,
    before: Optional[datetime] = None,
    unread_only: bool = False,
) -> Dict[str, Any]:
    """One newest-first page of a staff member's bell, plus the unread badge."""
    limit = max(1, min(int(limit), MAX_LIMIT))

    where = ["recipient_id = %s"]
    params: List[Any] = [recipient_id]
    if unread_only:
        where.append("read_at IS NULL")
    if before is not None:
        where.append("created_at < %s")
        params.append(before)

    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                f"""
                SELECT {NOTIFICATION_PUBLIC_COLUMNS}
                FROM notifications
                WHERE {' AND '.join(where)}
                ORDER BY created_at DESC, id DESC
                LIMIT %s
                """,
                tuple(params) + (limit,),
            )
            rows = await cur.fetchall()

            await cur.execute(
                "SELECT count(*) AS unread FROM notifications "
                "WHERE recipient_id = %s AND read_at IS NULL",
                (recipient_id,),
            )
            unread = await cur.fetchone()

    items = [serialize_notification(row) for row in rows]
    next_before = None
    if len(items) == limit:
        next_before = items[-1]["created_at"]
        if isinstance(next_before, datetime):
            next_before = next_before.isoformat()

    return {
        "items": items,
        "unread_count": int(unread["unread"]) if unread else 0,
        "next_before": next_before,
    }


async def unread_count(recipient_id: str) -> int:
    """The badge number only — one index-only count, safe to poll."""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT count(*) AS unread FROM notifications "
                "WHERE recipient_id = %s AND read_at IS NULL",
                (recipient_id,),
            )
            row = await cur.fetchone()
    return int(row["unread"]) if row else 0


async def mark_read(recipient_id: str, notification_id: str) -> bool:
    """Mark one entry read. Returns whether it belonged to the caller."""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                UPDATE notifications
                SET read_at = now(), updated_at = now()
                WHERE id = %s AND recipient_id = %s AND read_at IS NULL
                """,
                (notification_id, recipient_id),
            )
            found = cur.rowcount > 0
            if not found:
                # Already read is not a failure; it just returns the same state.
                await cur.execute(
                    "SELECT 1 FROM notifications WHERE id = %s AND recipient_id = %s",
                    (notification_id, recipient_id),
                )
                found = (await cur.fetchone()) is not None
            await conn.commit()
    return found


async def mark_all_read(recipient_id: str) -> None:
    """Clear the badge in one statement."""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                UPDATE notifications
                SET read_at = now(), updated_at = now()
                WHERE recipient_id = %s AND read_at IS NULL
                """,
                (recipient_id,),
            )
            await conn.commit()


# -------------------------------------------------------------- writers -----


async def notify_lead_created(lead_id: str) -> None:
    """Tell the staff who work leads that a new enquiry was captured."""
    try:
        facts = await _lead_facts(lead_id)
        if facts is None:
            return

        name = _display_name(facts)
        staff = await _staff_recipients(roles=NOTIFY_ROLES)
        recipients = [str(member["id"]) for member in staff]
        if not recipients:
            return

        title = f"New lead: {name}"
        # The practice and the page are what staff triage on, in that order:
        # "which business" then "what did they ask about".
        detail = facts.get("business_name") or facts.get("practice_name")
        page = facts.get("source_page")
        body = " · ".join(part for part in (detail, page) if part) or None

        await _store(
            recipients,
            kind=NotificationKind.LEAD_CREATED,
            title=title,
            body=body,
            link=LEADS_PATH,
            entity_type="lead",
            entity_id=lead_id,
            payload={
                "lead_id": lead_id,
                "submission_id": _as_str(facts.get("submission_id")),
                "name": name,
                "stage": facts.get("stage"),
                "source_page": page,
            },
        )
        await publish_staff_event(
            build_event(
                EventType.LEAD_CREATED,
                title=title,
                body=body,
                link=LEADS_PATH,
                entity_type="lead",
                entity_id=lead_id,
                payload={"lead_id": lead_id, "name": name},
                target_user_ids=recipients,
                # A viewer gets no bell row, but every open pipeline view must
                # still refresh when a lead arrives.
                target_roles=READER_ROLES,
            )
        )
        # Email is the second channel for the same audience: admins and
        # editors who are not watching the bell. Best effort, never fatal.
        emailed = await send_lead_created_emails(facts, staff)
        logger.info(
            "Notification: lead created lead=%s recipients=%s emailed=%s",
            lead_id,
            len(recipients),
            emailed,
        )
    except Exception:  # noqa: BLE001 - never break intake for a notification
        logger.exception("Notification failed: lead created lead=%s", lead_id)


async def notify_lead_assigned(
    lead_id: str, *, owner_id: Optional[str], actor_id: Optional[str] = None
) -> bool:
    """Tell the new owner a lead is theirs. ``False`` means nobody was told."""
    try:
        if not owner_id:
            return False
        # Assigning a lead to yourself is not news.
        if actor_id and str(actor_id) == str(owner_id):
            return False

        facts = await _lead_facts(lead_id)
        if facts is None:
            return False

        name = _display_name(facts)
        title = "Lead assigned to you"
        detail = facts.get("business_name") or facts.get("practice_name")
        body = f"{name} is now yours to work" + (f" · {detail}" if detail and detail != name else "")

        await _store(
            [str(owner_id)],
            kind=NotificationKind.LEAD_ASSIGNED,
            title=title,
            body=body,
            link=LEADS_PATH,
            entity_type="lead",
            entity_id=lead_id,
            payload={
                "lead_id": lead_id,
                "name": name,
                "owner_id": str(owner_id),
                "assigned_by": _as_str(actor_id),
            },
        )
        await publish_staff_event(
            build_event(
                EventType.LEAD_ASSIGNED,
                title=title,
                body=body,
                link=LEADS_PATH,
                entity_type="lead",
                entity_id=lead_id,
                payload={"lead_id": lead_id, "name": name},
                target_user_ids=[str(owner_id)],
            )
        )
        logger.info("Notification: lead assigned lead=%s owner=%s", lead_id, owner_id)
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Notification failed: lead assigned lead=%s", lead_id)
        return False


async def notify_booking_created(booking_id: str) -> None:
    """Tell the staff who work leads that a discovery call was booked."""
    try:
        facts = await _booking_facts(booking_id)
        if facts is None:
            return

        name = _display_name(facts)
        start = facts.get("start_utc")
        when = _format_slot(start)
        method = _method_label(facts.get("meeting_method"))
        title = "New discovery call booked"
        body = " · ".join(part for part in (name, when, method) if part) or None

        staff = await _staff_recipients(roles=NOTIFY_ROLES)
        recipients = [str(member["id"]) for member in staff]
        owner = _as_str(facts.get("owner"))
        if owner and owner not in recipients:
            recipients.append(owner)
        if not recipients:
            return

        await _store(
            recipients,
            kind=NotificationKind.BOOKING_CREATED,
            title=title,
            body=body,
            link=BOOKINGS_PATH,
            entity_type="booking",
            entity_id=booking_id,
            payload={
                "booking_id": booking_id,
                "booking_ref": facts.get("booking_ref"),
                "lead_id": _as_str(facts.get("lead_id")),
                "name": name,
                "start_utc": start.isoformat() if isinstance(start, datetime) else None,
                "meeting_method": facts.get("meeting_method"),
            },
        )
        await publish_staff_event(
            build_event(
                EventType.BOOKING_CREATED,
                title=title,
                body=body,
                link=BOOKINGS_PATH,
                entity_type="booking",
                entity_id=booking_id,
                payload={
                    "booking_id": booking_id,
                    "lead_id": _as_str(facts.get("lead_id")),
                    "name": name,
                },
                target_user_ids=recipients,
                target_roles=READER_ROLES,
            )
        )
        # The booking email mirrors the Meeting section (no questionnaire
        # answers) and goes to active admins and editors only.
        emailed = await send_booking_created_emails(facts, staff)
        logger.info(
            "Notification: booking created booking=%s recipients=%s emailed=%s",
            booking_id,
            len(recipients),
            emailed,
        )
    except Exception:  # noqa: BLE001
        logger.exception("Notification failed: booking created booking=%s", booking_id)


async def publish_booking_changed(
    booking_id: str,
    *,
    changes: Optional[Sequence[str]] = None,
    actor_id: Optional[str] = None,
) -> None:
    """Push "this booking changed" so open tables refetch. Stores no rows.

    Used for sync updates and staff edits: the Bookings list, dashboard and
    calendar all show the same rows, and a change made by the sync loop or one
    person must show up for everyone looking at them.
    """
    try:
        event = build_event(
            EventType.BOOKING_UPDATED,
            title="Bookings updated",
            link=BOOKINGS_PATH,
            entity_type="booking",
            entity_id=booking_id,
            payload={
                "booking_id": booking_id,
                "changes": list(changes or ()),
                "actor_id": _as_str(actor_id),
            },
            target_roles=READER_ROLES,
        )
        await publish_staff_event(event)
    except Exception:  # noqa: BLE001
        logger.exception("Realtime failed: booking updated booking=%s", booking_id)


async def notify_booking_cancelled(
    booking_id: str,
    *,
    by: Optional[str] = None,
    reason: Optional[str] = None,
    actor_id: Optional[str] = None,
) -> None:
    """Tell the staff who work leads that a discovery call was cancelled."""
    try:
        facts = await _booking_facts(booking_id)
        if facts is None:
            return

        name = _display_name(facts)
        start = facts.get("start_utc")
        when = _format_slot(start)
        cause = _cancellation_label(by)
        if reason:
            cause = f"{cause} \u2014 {reason}" if cause else reason
        title = "Discovery call cancelled"
        body = " \u00b7 ".join(part for part in (name, when, cause) if part) or None

        staff = await _staff_recipients(roles=NOTIFY_ROLES)
        recipients = [str(member["id"]) for member in staff]
        owner = _as_str(facts.get("owner"))
        if owner and owner not in recipients:
            recipients.append(owner)
        if not recipients:
            return

        await _store(
            recipients,
            kind=NotificationKind.BOOKING_CANCELLED,
            title=title,
            body=body,
            link=BOOKINGS_PATH,
            entity_type="booking",
            entity_id=booking_id,
            payload={
                "booking_id": booking_id,
                "booking_ref": facts.get("booking_ref"),
                "lead_id": _as_str(facts.get("lead_id")),
                "name": name,
                "start_utc": start.isoformat() if isinstance(start, datetime) else None,
                "cancelled_by": by,
                "reason": reason,
                "actor_id": _as_str(actor_id),
            },
        )
        await publish_staff_event(
            build_event(
                EventType.BOOKING_CANCELLED,
                title=title,
                body=body,
                link=BOOKINGS_PATH,
                entity_type="booking",
                entity_id=booking_id,
                payload={
                    "booking_id": booking_id,
                    "lead_id": _as_str(facts.get("lead_id")),
                    "name": name,
                    "cancelled_by": by,
                },
                target_user_ids=recipients,
                target_roles=READER_ROLES,
            )
        )
        logger.info(
            "Notification: booking cancelled booking=%s recipients=%s",
            booking_id,
            len(recipients),
        )
    except Exception:  # noqa: BLE001
        logger.exception("Notification failed: booking cancelled booking=%s", booking_id)


async def publish_lead_changed(
    lead_id: str, *, changes: Sequence[str], actor_id: Optional[str] = None
) -> None:
    """Push "this lead changed" so open tables refetch. Stores no rows.

    Every reader role is targeted: the Leads list, the Bookings list and the
    dashboard queue all embed this lead, and a change made by one person must
    show up for everyone looking at the same pipeline.
    """
    try:
        event = build_event(
            EventType.LEAD_UPDATED,
            title="Lead updated",
            link=LEADS_PATH,
            entity_type="lead",
            entity_id=lead_id,
            payload={
                "lead_id": lead_id,
                "changes": list(changes),
                "actor_id": _as_str(actor_id),
            },
            target_roles=READER_ROLES,
        )
        await publish_staff_event(event)
    except Exception:  # noqa: BLE001
        logger.exception("Realtime failed: lead updated lead=%s", lead_id)


# -------------------------------------------------------------- internals ---


async def _staff_recipients(*, roles: Iterable[str]) -> List[Dict[str, Any]]:
    """Active staff in ``roles`` with the fields the bell and email need."""
    wanted = [str(role) for role in roles]
    if not wanted:
        return []

    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT id, name, email
                FROM users
                WHERE status = 'active' AND role::text = ANY(%s)
                ORDER BY created_at, id
                """,
                (wanted,),
            )
            rows = await cur.fetchall()

    return [dict(row) for row in rows]


async def _store(
    recipients: Sequence[str],
    *,
    kind: str,
    title: str,
    body: Optional[str],
    link: Optional[str],
    entity_type: Optional[str],
    entity_id: Optional[str],
    payload: Dict[str, Any],
) -> None:
    """Insert one row per recipient in a single statement batch."""
    if not recipients:
        return

    rows = [
        (
            recipient_id,
            kind,
            title,
            body,
            link,
            entity_type,
            entity_id,
            Jsonb(payload),
        )
        for recipient_id in recipients
    ]

    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.executemany(
                """
                INSERT INTO notifications
                    (recipient_id, kind, title, body, link, entity_type,
                     entity_id, payload)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                rows,
            )
            await conn.commit()


async def _lead_facts(lead_id: str) -> Optional[Dict[str, Any]]:
    """The facts a lead notification (bell and email) quotes."""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT l.id, l.submission_id, l.stage, l.owner, l.source_page,
                       l.source, l.business_name,
                       src.name AS source_name,
                       fs.first_name, fs.last_name, fs.practice_name,
                       fs.email, fs.telephone, fs.telephone_raw, fs.sector,
                       fs.message, fs.services,
                       fs.source_page AS submission_source_page
                FROM leads l
                JOIN form_submissions fs ON fs.id = l.submission_id
                LEFT JOIN lead_sources src ON src.slug = l.source
                WHERE l.id = %s
                """,
                (lead_id,),
            )
            return await cur.fetchone()


async def _booking_facts(booking_id: str) -> Optional[Dict[str, Any]]:
    """The facts a booking notification quotes, in one query.

    Questionnaire answers are deliberately not selected: staff read them in
    the CRM, not in the notification email.
    """
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT b.id, b.booking_ref, b.lead_id, b.start_utc, b.end_utc,
                       b.meeting_method, b.profession, b.status, b.join_url,
                       b.source, b.created_at AS booked_at,
                       l.owner, l.business_name, l.source_page, l.source,
                       src.name AS source_name,
                       fs.first_name, fs.last_name, fs.practice_name,
                       fs.email, fs.telephone, fs.telephone_raw, fs.sector
                FROM bookings b
                JOIN leads l ON l.id = b.lead_id
                JOIN form_submissions fs ON fs.id = l.submission_id
                LEFT JOIN lead_sources src ON src.slug = l.source
                WHERE b.id = %s
                """,
                (booking_id,),
            )
            return await cur.fetchone()


def _display_name(facts: Dict[str, Any]) -> str:
    """The person first, the business second — how staff say it out loud."""
    person = " ".join(
        part
        for part in (
            (facts.get("first_name") or "").strip(),
            (facts.get("last_name") or "").strip(),
        )
        if part
    )
    return (
        person
        or (facts.get("business_name") or "").strip()
        or (facts.get("practice_name") or "").strip()
        or "New enquiry"
    )


def _format_slot(value: Any) -> Optional[str]:
    """``Thu 18 Dec, 15:30`` in UK time, or ``None`` for a missing slot."""
    if not isinstance(value, datetime):
        return None
    try:
        local = value.astimezone(_DISPLAY_ZONE)
    except Exception:  # pragma: no cover - naive datetimes are stored as UTC
        local = value
    return local.strftime("%a %d %b, %H:%M")


def _method_label(method: Any) -> Optional[str]:
    return {
        "phone": "Phone call",
        "zoom": "Zoom",
        "teams": "Microsoft Teams",
    }.get(str(method or ""), None)


def _cancellation_label(by: Any) -> Optional[str]:
    return {
        "invitee": "Cancelled by the invitee",
        "host": "Cancelled in Calendly",
        "staff": "Cancelled by staff",
    }.get(str(by or "").lower(), None)


def _as_str(value: Any) -> Optional[str]:
    return str(value) if value else None

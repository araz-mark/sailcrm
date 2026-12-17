"""The admin dashboard's follow-up queue.

One read answers "who do I need to chase": every lead whose ``followup_date``
falls inside the coming window, plus every overdue lead that is still being
worked. It is deliberately shaped as the lead drawer's payload rather than a
list row — submission detail, pipeline state, the Calendly appointment, the
tracking that brought the enquiry in, and the reserved slots for the sections
the drawer will grow (notes, proposals, documents, workflows) — so opening a row
never costs a second round trip.

Caching, because this is the dashboard's first paint:

* The payload is stored as JSON in Redis (``backend/libs/cache/store``) under a
  key that embeds a revision counter.
* Writes bump that counter (``invalidate_followup_queue``), so a moved
  follow-up date is visible on the next load instead of after the TTL.
* ``CACHE_TTL_SECONDS`` is the staleness ceiling for *other* writers — a row
  added by a service that does not bump the counter still lands within it.
  Keep it short: this queue is the page staff leave open all day.
* A cache miss, an unreachable Redis or a malformed entry all fall through to
  the query; the endpoint never answers 500 because the cache is unhappy.

The window is evaluated by Postgres (``now()``), not by Python: the database
clock is what ``timestamptz`` values were written against, so a container with a
skewed clock cannot quietly shift the boundary.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from backend.libs.cache import store as cache
from backend.libs.common.logging import get_logger
from backend.libs.contracts.models.form_submission import (
    SUBMISSION_DETAIL_COLUMNS,
    serialize_submission,
)
from backend.libs.contracts.models.lead import LeadStage
from backend.libs.db.connection import get_db_connection

logger = get_logger(__name__)

# Deployment knobs, read once: they describe the box, not the request.
DEFAULT_WINDOW_DAYS = 30
MAX_WINDOW_DAYS = 90
MAX_ITEMS = 200
CACHE_TTL_SECONDS = max(1, int(os.getenv("DASHBOARD_CACHE_TTL_SECONDS", "45")))

_CACHE_NAMESPACE = "dashboard:followups"
_REVISION_KEY = "dashboard:followups:rev"

# Overdue first is the useful order for a work queue, and it is free: the
# column is indexed, and ascending means the most overdue lead leads the list.
_ORDER_SQL = "ORDER BY l.followup_date ASC, l.id ASC"

_BUCKET_SQL = """
    CASE WHEN l.followup_date < now() THEN 'overdue' ELSE 'upcoming' END
        AS queue_bucket,
    CEIL(EXTRACT(EPOCH FROM (l.followup_date - now())) / 86400)::int
        AS queue_days_from_now
"""


def build_queue_filter(
    *, days: int = DEFAULT_WINDOW_DAYS, include_spam: bool = False
) -> Tuple[str, List[Any]]:
    """The WHERE clause selecting the queue, and its parameters.

    Two populations, one scan:

    * **Upcoming** — a follow-up date within the window, whatever the lead's
      status: booking a chase for a lead you then won is a mistake the list
      should show, not hide.
    * **Overdue** — a past date *only* while ``open_status = 'active'``. An
      inactive lead's missed follow-up is history; re-raising it every morning
      is how a work queue becomes noise.

    Spam is excluded by default for the same reason the submissions list hides
    it. ``days`` is clamped by the caller, not here, so the SQL stays a pure
    function of its arguments.
    """
    where = [
        "l.followup_date IS NOT NULL",
        "l.followup_date <= now() + (%s::int * interval '1 day')",
        "(l.followup_date >= now() OR l.open_status = 'active'::lead_open_status)",
    ]
    params: List[Any] = [int(days)]
    if not include_spam:
        where.append("l.stage <> %s")
        params.append(LeadStage.SPAM.value)
    return " AND ".join(where), params


def empty_tracking(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Tracking as intake captured it, before any campaign evidence is joined."""
    return {
        "page_url": row.get("page_url"),
        "referrer": row.get("referrer"),
        "source_page": row.get("source_page"),
        "form_key": row.get("form_key"),
        "website": row.get("lead_website"),
        "visitor_id": None,
        "session_id": None,
        "first_touch": None,
        "last_touch": None,
    }


def empty_related() -> Dict[str, List[Dict[str, Any]]]:
    """The drawer sections that do not exist yet.

    Kept in one place so adding notes (or proposals, documents, workflows)
    means replacing an empty list with a loader, not editing the contract.
    Each loader must be optional-by-design: a section that fails to load
    returns ``[]`` and logs, because a missing notes table must never blank the
    dashboard.
    """
    return {"notes": [], "proposals": [], "documents": [], "workflows": []}


def _iso(value: Optional[datetime]) -> Optional[str]:
    """Serialise a timestamp for the cache; ``None`` stays ``None``."""
    return value.isoformat() if value else None


def _touch(row: Mapping[str, Any], prefix: str) -> Optional[Dict[str, Any]]:
    """Flatten one joined marketing touch (``ft_``/``lt_`` prefixed columns)."""
    source = row.get(f"{prefix}_source")
    if source is None and row.get(f"{prefix}_occurred_at") is None:
        return None
    return {
        "source": source,
        "channel": row.get(f"{prefix}_channel"),
        "utm_source": row.get(f"{prefix}_utm_source"),
        "utm_medium": row.get(f"{prefix}_utm_medium"),
        "utm_campaign": row.get(f"{prefix}_utm_campaign"),
        "gclid": row.get(f"{prefix}_gclid"),
        "fbclid": row.get(f"{prefix}_fbclid"),
        "landing_url": row.get(f"{prefix}_landing_url"),
        "occurred_at": _iso(row.get(f"{prefix}_occurred_at")),
    }


def booking_payload(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Map a ``bookings`` row to the dashboard's appointment shape."""
    start, end = row["start_utc"], row["end_utc"]
    duration = int(round((end - start).total_seconds() / 60)) if start and end else 0
    return {
        "id": str(row["id"]),
        "booking_ref": row["booking_ref"],
        "status": row["status"],
        "meeting_method": row["meeting_method"],
        "profession": row.get("profession"),
        "start_utc": _iso(start),
        "end_utc": _iso(end),
        "duration_minutes": duration,
        "invitee_timezone": row["invitee_timezone"],
        "location_kind": row.get("location_kind"),
        "location_value": row.get("location_value"),
        "location_fallback": bool(row.get("location_fallback")),
        "join_url": row.get("join_url"),
        "cancel_url": row.get("cancel_url"),
        "reschedule_url": row.get("reschedule_url"),
        "questions_skipped": bool(row.get("questions_skipped")),
        "answers_count": int(row.get("answers_count") or 0),
        "created_at": _iso(row["created_at"]),
    }


def pick_booking(
    bookings: Sequence[Dict[str, Any]], rows: Sequence[Mapping[str, Any]], now: datetime
) -> Optional[Dict[str, Any]]:
    """The appointment staff care about next.

    Still-booked calls win, soonest first; when every call has passed (or was
    cancelled) the most recent one is shown, because "what happened last" is
    the next question the drawer answers. ``rows`` and ``bookings`` are the same
    list zipped, ordered newest start first by the query.
    """
    upcoming: Optional[int] = None
    for index, row in enumerate(rows):
        start = row["start_utc"]
        if row["status"] != "booked" or not start or start < now:
            continue
        if upcoming is None or start < rows[upcoming]["start_utc"]:
            upcoming = index
    if upcoming is not None:
        return bookings[upcoming]
    return bookings[0] if bookings else None


class DashboardService:
    """Reads behind the admin dashboard. Every method is cache-first."""

    async def followup_queue(
        self,
        *,
        days: int = DEFAULT_WINDOW_DAYS,
        include_spam: bool = False,
        limit: int = MAX_ITEMS,
        refresh: bool = False,
    ) -> Dict[str, Any]:
        """Leads due a follow-up, in the shape the drawer renders."""
        days = max(1, min(int(days), MAX_WINDOW_DAYS))
        limit = max(1, min(int(limit), MAX_ITEMS))

        cache_key = await self._cache_key(days, include_spam, limit)
        if cache_key and not refresh:
            cached = await cache.get_json(cache_key)
            if cached is not None:
                try:
                    cached["meta"]["cached"] = True
                    # Prove the entry still fits the contract before trusting it:
                    # a deploy that widened the payload must not serve a shape the
                    # current response model rejects.
                    from backend.services.forms.src.api.schemas import (
                        FollowupQueueResponse,
                    )

                    FollowupQueueResponse(**cached)
                    return cached
                except Exception:  # noqa: BLE001 - stale shape, rebuild
                    logger.warning(
                        "Cache entry %s no longer matches the queue schema; rebuilding",
                        cache_key,
                    )

        payload = await self._load(days=days, include_spam=include_spam, limit=limit)
        if cache_key:
            await cache.set_json(cache_key, payload, CACHE_TTL_SECONDS)
        return payload

    async def _cache_key(
        self, days: int, include_spam: bool, limit: int
    ) -> Optional[str]:
        """Key for this shape of queue, or ``None`` when Redis is unavailable.

        Reading the revision is the only extra command a cache hit costs. A
        missing counter is revision 0 (the first deploy has never written), so
        only an unreachable client disables caching — otherwise the queue would
        never be cached at all.
        """
        if await cache.get_client() is None:
            return None
        revision = await cache.get_int(cache.key(_REVISION_KEY)) or 0
        return cache.key(_CACHE_NAMESPACE, revision, days, int(bool(include_spam)), limit)

    async def _load(
        self, *, days: int, include_spam: bool, limit: int
    ) -> Dict[str, Any]:
        where_sql, params = build_queue_filter(days=days, include_spam=include_spam)

        async with get_db_connection(autocommit=True) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"""
                    SELECT {SUBMISSION_DETAIL_COLUMNS}, {_BUCKET_SQL}
                    FROM form_submissions fs
                    JOIN leads l ON l.submission_id = fs.id
                    WHERE {where_sql}
                    {_ORDER_SQL}
                    LIMIT %s
                    """,
                    tuple(params) + (limit,),
                )
                rows = await cur.fetchall()

                lead_ids = [row["lead_id"] for row in rows]
                submission_ids = [row["id"] for row in rows]

                bookings = await self._bookings(cur, lead_ids) if lead_ids else {}
                tracking = await self._tracking(cur, submission_ids) if submission_ids else {}

        now = datetime.now(timezone.utc)
        items: List[Dict[str, Any]] = []
        for row in rows:
            lead_id = str(row["lead_id"])
            lead_bookings = bookings.get(lead_id, ([], []))
            appointments, appointment_rows = lead_bookings
            item = serialize_submission(row)
            item["bucket"] = row["queue_bucket"]
            item["days_from_now"] = row.get("queue_days_from_now")
            item["bookings"] = appointments
            item["booking"] = pick_booking(appointments, appointment_rows, now)
            item["tracking"] = {
                **empty_tracking(row),
                **tracking.get(str(row["id"]), {}),
            }
            item["related"] = empty_related()
            items.append(item)

        overdue = sum(1 for item in items if item["bucket"] == "overdue")
        return {
            "items": items,
            "meta": {
                "window_days": days,
                "include_spam": include_spam,
                "limit": limit,
                "total_items": len(items),
                "overdue_items": overdue,
                "upcoming_items": len(items) - overdue,
                "generated_at": now.isoformat(),
                "ttl_seconds": CACHE_TTL_SECONDS,
                "cached": False,
            },
        }

    async def _bookings(
        self, cur: Any, lead_ids: Sequence[Any]
    ) -> Dict[str, Tuple[List[Dict[str, Any]], List[Mapping[str, Any]]]]:
        """Every appointment for these leads, keyed by lead id.

        One query for the page: a per-lead lookup would put the queue's cost at
        the mercy of how many leads happen to be due today. The answer count
        rides along as a scalar subquery so "Read the answers" knows whether it
        has anything to open without loading the questionnaire.
        """
        await cur.execute(
            """
            SELECT b.id, b.lead_id, b.booking_ref, b.status, b.meeting_method,
                   b.profession, b.start_utc, b.end_utc, b.invitee_timezone,
                   b.location_kind, b.location_value, b.location_fallback,
                   b.join_url, b.cancel_url, b.reschedule_url, b.questions_skipped,
                   b.created_at,
                   (SELECT count(*) FROM booking_question_answers qa
                     WHERE qa.booking_id = b.id) AS answers_count
            FROM bookings b
            WHERE b.lead_id = ANY(%s::uuid[])
            ORDER BY b.start_utc DESC, b.id DESC
            """,
            (list(lead_ids),),
        )
        rows = await cur.fetchall()

        grouped: Dict[str, Tuple[List[Dict[str, Any]], List[Mapping[str, Any]]]] = {}
        for row in rows:
            appointments, appointment_rows = grouped.setdefault(
                str(row["lead_id"]), ([], [])
            )
            appointments.append(booking_payload(row))
            appointment_rows.append(row)
        return grouped

    async def _tracking(
        self, cur: Any, submission_ids: Sequence[Any]
    ) -> Dict[str, Dict[str, Any]]:
        """The attribution row per submission, with its first and last touch.

        Absent rows are normal: a visitor who refused analytics consent still
        gets a lead, just without campaign evidence.
        """
        await cur.execute(
            """
            SELECT fsa.form_submission_id, fsa.visitor_id, fsa.session_id,
                   ft.source AS ft_source, ft.channel AS ft_channel,
                   ft.utm_source AS ft_utm_source, ft.utm_medium AS ft_utm_medium,
                   ft.utm_campaign AS ft_utm_campaign, ft.gclid AS ft_gclid,
                   ft.fbclid AS ft_fbclid, ft.landing_url AS ft_landing_url,
                   ft.occurred_at AS ft_occurred_at,
                   lt.source AS lt_source, lt.channel AS lt_channel,
                   lt.utm_source AS lt_utm_source, lt.utm_medium AS lt_utm_medium,
                   lt.utm_campaign AS lt_utm_campaign, lt.gclid AS lt_gclid,
                   lt.fbclid AS lt_fbclid, lt.landing_url AS lt_landing_url,
                   lt.occurred_at AS lt_occurred_at
            FROM form_submission_attributions fsa
            LEFT JOIN tracking_marketing_touches ft ON ft.id = fsa.first_touch_id
            LEFT JOIN tracking_marketing_touches lt ON lt.id = fsa.last_touch_id
            WHERE fsa.form_submission_id = ANY(%s::uuid[])
            """,
            (list(submission_ids),),
        )
        rows = await cur.fetchall()
        return {
            str(row["form_submission_id"]): {
                "visitor_id": str(row["visitor_id"]) if row["visitor_id"] else None,
                "session_id": str(row["session_id"]) if row["session_id"] else None,
                "first_touch": _touch(row, "ft"),
                "last_touch": _touch(row, "lt"),
            }
            for row in rows
        }


async def invalidate_followup_queue() -> None:
    """Make every cached queue rebuild on its next read.

    Called after a lead write commits. It bumps a counter instead of deleting
    keys because the queue is cached per parameter set (window, spam flag,
    limit) and the write path has no business enumerating them — one ``INCR``
    invalidates all of them. Failures are logged and ignored: a stale dashboard
    for one TTL is acceptable, a failed enquiry update is not.
    """
    revision = await cache.increment(cache.key(_REVISION_KEY))
    if revision is None:
        logger.warning("Follow-up queue cache not invalidated (cache unavailable)")
        return
    logger.info("Follow-up queue cache invalidated (revision %s)", revision)


_service: Optional[DashboardService] = None


def get_dashboard_service() -> DashboardService:
    """Process-wide service instance, matching the other forms services."""
    global _service
    if _service is None:
        _service = DashboardService()
    return _service

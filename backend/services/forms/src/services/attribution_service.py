"""Tracking writes made when a website form creates a lead.

The browser posts the visitor/session/page-view ids it already sent to the
collector, plus the landing record — the only place a click id survives the
multi-page navigation between the ad and the service page. This module links
that journey to the submission and its lead:

* ``form_submission_attributions`` — exactly one row per submission, pointing
  at the visitor, session, page view and the session's first/last touch.
* ``lead_visitor_links`` — the visitor became a known lead.
* ``ad_conversion_sync_events`` — a pending (or consent-suppressed) conversion
  for a session that arrived with a Google or Meta click id.

Everything runs in the caller's transaction, inside a savepoint: a tracking
write must never lose an enquiry. Repeat writes are no-ops — the attribution
row is unique per submission, the lead/visitor link is a composite key, and a
conversion is keyed by ``(platform, external_event_id)``.

No ids means no tracking. ``track.js`` only mints them after analytics consent
was granted, so an absent visitor id is a rejection, not a bug, and the
submission keeps its own ``page_url``/``referrer`` evidence untouched.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Mapping, Optional
from uuid import UUID

from backend.libs.attribution import TouchClassification, ad_platform, clean_url
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

# ``lead_visitor_links.link_method`` for a form submission.
LINK_METHOD = "form_submission"

# Conversion name handed to the ad platforms. One event for both: Meta's
# standard event and the Google Ads conversion action are both "lead".
AD_EVENT_NAME = "lead"


async def resolve_lead_source_slug(cur: Any, suggested: Optional[str]) -> Optional[str]:
    """Return the slug when the staff catalogue owns it, else ``None``.

    Intake never invents a source: the classifier's suggestion only becomes
    ``leads.source`` when Settings → Sources already contains that row, so a
    campaign the company has not named stays unclassified. A retired (inactive)
    row is still a true fact about where the lead came from, so it is assigned
    and staff can re-attribute it.
    """
    if not suggested:
        return None

    await cur.execute("SELECT slug FROM lead_sources WHERE slug = %s", (suggested,))
    row = await cur.fetchone()
    return row["slug"] if row else None


async def record_submission_attribution(
    cur: Any,
    *,
    submission_id: UUID,
    lead_id: UUID,
    visitor_id: Optional[UUID],
    session_id: Optional[UUID],
    page_view_id: Optional[UUID],
    touch: Mapping[str, Any],
    classification: TouchClassification,
    occurred_at: datetime,
) -> Dict[str, Any]:
    """Link one submission to the visitor journey that produced it.

    Returns a small summary for the intake log; it never raises on a missing or
    mismatched session, because the enquiry is already stored and an
    attribution problem is not the visitor's problem.
    """
    summary: Dict[str, Any] = {
        "linked": False,
        "visitor": False,
        "touch": False,
        "conversion": None,
    }

    if visitor_id is None or session_id is None:
        summary["reason"] = "missing_ids"
        return summary

    await _touch_visitor(cur, visitor_id, occurred_at)
    summary["visitor"] = True

    # The WHERE clause is the ownership check: a session id that belongs to a
    # different visitor (stale tab, tampered body) updates nothing and returns
    # no row, so nothing is attributed to the wrong journey.
    await cur.execute(
        """
        INSERT INTO tracking_sessions (
            id, visitor_id, started_at, last_activity_at,
            landing_url, initial_referrer_url
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE
        SET last_activity_at = GREATEST(
                tracking_sessions.last_activity_at, EXCLUDED.last_activity_at
            ),
            landing_url = COALESCE(tracking_sessions.landing_url, EXCLUDED.landing_url),
            initial_referrer_url = COALESCE(
                tracking_sessions.initial_referrer_url, EXCLUDED.initial_referrer_url
            )
        WHERE tracking_sessions.visitor_id = EXCLUDED.visitor_id
        RETURNING id
        """,
        (
            session_id,
            visitor_id,
            occurred_at,
            occurred_at,
            clean_url(touch.get("url"), strip_touch_params=True),
            clean_url(touch.get("ref")),
        ),
    )
    if not await cur.fetchone():
        summary["reason"] = "session_visitor_mismatch"
        logger.warning(
            "Tracking attribution skipped: session %s does not belong to visitor %s",
            session_id,
            visitor_id,
        )
        return summary

    summary["touch"] = await _ensure_landing_touch(
        cur, session_id, touch, classification, occurred_at
    )

    first_touch_id, last_touch_id = await _session_touch_bounds(cur, session_id)

    # The page view may not exist yet: ``track.js`` batches page views and
    # flushes on an idle callback, so a fast form can beat its own beacon. The
    # subselect turns that into NULL instead of a foreign-key error.
    await cur.execute(
        """
        INSERT INTO form_submission_attributions (
            form_submission_id, lead_id, visitor_id, session_id, page_view_id,
            first_touch_id, last_touch_id
        )
        VALUES (
            %s, %s, %s, %s,
            (SELECT id FROM tracking_page_views WHERE id = %s AND session_id = %s),
            %s, %s
        )
        ON CONFLICT (form_submission_id) DO NOTHING
        """,
        (
            submission_id,
            lead_id,
            visitor_id,
            session_id,
            page_view_id,
            session_id,
            first_touch_id,
            last_touch_id,
        ),
    )

    await cur.execute(
        """
        INSERT INTO lead_visitor_links (lead_id, visitor_id, link_method)
        VALUES (%s, %s, %s)
        ON CONFLICT DO NOTHING
        """,
        (lead_id, visitor_id, LINK_METHOD),
    )
    summary["linked"] = True

    summary["conversion"] = await _schedule_ad_conversion(
        cur,
        submission_id=submission_id,
        lead_id=lead_id,
        visitor_id=visitor_id,
        touch=touch,
        occurred_at=occurred_at,
    )
    return summary


async def _touch_visitor(cur: Any, visitor_id: UUID, now: datetime) -> None:
    """Upsert the visitor and heartbeat it, exactly as the collector does."""
    await cur.execute(
        """
        INSERT INTO tracking_visitors (id, first_seen_at, last_seen_at)
        VALUES (%s, %s, %s)
        ON CONFLICT (id) DO UPDATE
        SET last_seen_at = GREATEST(
                tracking_visitors.last_seen_at, EXCLUDED.last_seen_at
            )
        """,
        (visitor_id, now, now),
    )


async def _ensure_landing_touch(
    cur: Any,
    session_id: UUID,
    touch: Mapping[str, Any],
    classification: TouchClassification,
    now: datetime,
) -> bool:
    """Write the session's touch when the collector's batch has not arrived.

    Mirrors ``TrackingService._record_landing_touch`` column for column; keep
    the two in sync. The ``NOT EXISTS`` guard is the dedupe: one touch per
    session, whichever path writes it first.
    """
    await cur.execute(
        """
        INSERT INTO tracking_marketing_touches (
            session_id, occurred_at, source, channel,
            utm_source, utm_medium, utm_campaign, utm_id, utm_term, utm_content,
            gclid, gbraid, wbraid, gad_source, fbclid,
            landing_url, referrer_url
        )
        SELECT %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        WHERE NOT EXISTS (
            SELECT 1 FROM tracking_marketing_touches WHERE session_id = %s
        )
        RETURNING id
        """,
        (
            session_id,
            now,
            classification.source[:80],
            classification.channel[:80],
            _text(touch.get("utm_source"), 255),
            _text(touch.get("utm_medium"), 255),
            _text(touch.get("utm_campaign"), 500),
            _text(touch.get("utm_id"), 255),
            _text(touch.get("utm_term"), 255),
            _text(touch.get("utm_content"), 255),
            _text(touch.get("gclid"), 2048),
            _text(touch.get("gbraid"), 2048),
            _text(touch.get("wbraid"), 2048),
            _text(touch.get("gad_source"), 80),
            _text(touch.get("fbclid"), 2048),
            _text(touch.get("url"), 2048),
            _text(touch.get("ref"), 2048),
            session_id,
        ),
    )
    return bool(await cur.fetchone())


async def _session_touch_bounds(cur: Any, session_id: UUID) -> tuple:
    """First and last touch of one session, as the attribution row stores them."""
    await cur.execute(
        """
        SELECT id FROM tracking_marketing_touches
        WHERE session_id = %s
        ORDER BY occurred_at, id
        """,
        (session_id,),
    )
    rows = await cur.fetchall()
    if not rows:
        return None, None
    return rows[0]["id"], rows[-1]["id"]


async def _latest_consent(cur: Any, visitor_id: UUID) -> Optional[Dict[str, Any]]:
    """The visitor's most recent consent decision, if one was recorded."""
    await cur.execute(
        """
        SELECT id, ads_storage_allowed, ad_user_data_allowed
        FROM tracking_consent_events
        WHERE visitor_id = %s
        ORDER BY recorded_at DESC, id DESC
        LIMIT 1
        """,
        (visitor_id,),
    )
    return await cur.fetchone()


async def _schedule_ad_conversion(
    cur: Any,
    *,
    submission_id: UUID,
    lead_id: UUID,
    visitor_id: UUID,
    touch: Mapping[str, Any],
    occurred_at: datetime,
) -> Optional[str]:
    """Queue (or suppress) a server-side conversion for a click-id visit.

    ``external_event_id`` is the lead id: stable across retries, which is what
    makes the worker's re-runs idempotent. Without a stored consent decision or
    with ad consent denied, the row is written as ``suppressed`` — the audit
    trail says the conversion existed and why it was not sent.
    """
    platform = ad_platform(touch)
    if platform is None:
        return None

    consent = await _latest_consent(cur, visitor_id)
    if not consent:
        return None

    allowed = bool(consent["ads_storage_allowed"]) and bool(
        consent["ad_user_data_allowed"]
    )

    await cur.execute(
        """
        INSERT INTO ad_conversion_sync_events (
            lead_id, form_submission_id, consent_event_id, platform, event_name,
            external_event_id, conversion_occurred_at, status, next_attempt_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (platform, external_event_id) DO NOTHING
        """,
        (
            lead_id,
            submission_id,
            consent["id"],
            platform,
            AD_EVENT_NAME,
            str(lead_id),
            occurred_at,
            "pending" if allowed else "suppressed",
            occurred_at if allowed else None,
        ),
    )
    return f"{platform}:{'pending' if allowed else 'suppressed'}"


def _text(value: Any, limit: int) -> Optional[str]:
    """Bound one client-supplied value before it reaches a text column."""
    if value is None:
        return None
    text = str(value).strip()
    return text[:limit] if text else None

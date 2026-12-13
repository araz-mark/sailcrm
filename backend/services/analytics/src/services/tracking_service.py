"""Writes for the first-party tracking tables.

Raw psycopg like the rest of the backend: the ORM classes under
``libs/contracts/models/tracking.py`` exist so Alembic can see the tables, not
as a query layer.

Everything here is a projection of what a browser claimed. The rules that make
that safe:

* **Consent first.** A batch whose ``consent.analytics`` is false is counted and
  dropped. The consent endpoint is separate because a rejection must be stored
  without the ids it declines.
* **Server time wins.** Client timestamps are clamped to a window around
  ``now()`` so a wrong clock cannot write a session that ends before it starts
  (the tables have check constraints for exactly that).
* **Client ids are the idempotency keys.** ``visitor_id``, ``session_id`` and a
  page view's ``id`` are generated in the browser, so a retried beacon upserts
  the same rows instead of duplicating them. Named events have no such key and
  a retry can repeat one — acceptable, because dropping an event is worse than
  a rare duplicate.
* **One touch per session.** The landing record is only written if the session
  has no touch yet, which keeps ``tracking_marketing_touches`` at one row per
  visit even when the batch is replayed.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from psycopg.types.json import Jsonb

from backend.libs.attribution import classify_touch, clean_url
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.analytics.src.domain.schemas import (
    ConsentRecordRequest,
    TrackingCollectRequest,
    TrackingEventIn,
    TrackingLanding,
)

logger = get_logger(__name__)

# A browser clock may drift, but not by a day. Anything outside the window is
# replaced with server time rather than rejected: the beacon cannot read errors.
_CLOCK_SKEW_PAST = timedelta(hours=24)
_CLOCK_SKEW_FUTURE = timedelta(minutes=5)

# ``tracking_events.properties`` is an allowlist of small scalars. Enquirer
# fields belong to ``form_submissions``; nothing here may carry PII.
MAX_PROPERTIES = 20
MAX_PROPERTY_KEY = 40
MAX_PROPERTY_VALUE = 200

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clamp_time(value: Optional[datetime], now: datetime) -> datetime:
    """Server time for a missing, naive or implausible client timestamp."""
    if value is None:
        return now
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    if value < now - _CLOCK_SKEW_PAST or value > now + _CLOCK_SKEW_FUTURE:
        return now
    return value


def _clean_text(value: Optional[str], limit: int) -> Optional[str]:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    return text[:limit]


def _clean_properties(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only small scalars, in a bounded number of keys."""
    cleaned: Dict[str, Any] = {}
    for key, value in raw.items():
        if len(cleaned) >= MAX_PROPERTIES:
            break
        name = str(key)[:MAX_PROPERTY_KEY]
        if isinstance(value, bool) or isinstance(value, (int, float)):
            cleaned[name] = value
        elif isinstance(value, str):
            text = value.strip()
            if text:
                cleaned[name] = text[:MAX_PROPERTY_VALUE]
    return cleaned


class TrackingService:
    """Ingest and consent writes for the marketing site."""

    # --------------------------------------------------------------- collect

    async def ingest_batch(self, payload: TrackingCollectRequest) -> Dict[str, Any]:
        """Write one batch and return how much of it was stored.

        A batch without analytics consent is the client contradicting itself
        (``track.js`` never sends one), so it is acknowledged and dropped rather
        than raising: a beacon cannot read a 4xx.
        """
        if not payload.consent.analytics:
            logger.info("Tracking batch without consent dropped: site=%s", payload.site)
            return {"received": True, "stored": False, "accepted": 0}

        now = _now()
        accepted = 0

        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await self._touch_visitor(cur, payload.visitor_id, now)
                await self._touch_session(cur, payload, now)

                if payload.landing is not None:
                    await self._record_landing_touch(cur, payload.session_id, payload.landing, now)

                # Page views before events: an event's page_view_id subselect
                # needs the row to exist.
                page_views = [e for e in payload.events if e.type == "page_view"]
                events = [e for e in payload.events if e.type == "event"]

                for event in page_views:
                    if await self._upsert_page_view(cur, payload, event, now):
                        accepted += 1

                for event in events:
                    if await self._insert_event(cur, payload, event, now):
                        accepted += 1

            await conn.commit()

        logger.info(
            "Tracking batch stored: site=%s events=%s page_views=%s landing=%s",
            payload.site,
            len(events),
            len(page_views),
            payload.landing is not None,
        )
        return {"received": True, "stored": True, "accepted": accepted}

    async def _touch_visitor(self, cur: Any, visitor_id: Any, now: datetime) -> None:
        """Upsert the visitor and heartbeat it.

        The heartbeat is what retention pruning and "visitors this week" read,
        and it is the FK every other row in the journey points at.
        """
        await cur.execute(
            """
            INSERT INTO tracking_visitors (id, first_seen_at, last_seen_at)
            VALUES (%s, %s, %s)
            ON CONFLICT (id) DO UPDATE
            SET last_seen_at = GREATEST(tracking_visitors.last_seen_at, EXCLUDED.last_seen_at)
            """,
            (visitor_id, now, now),
        )

    async def _touch_session(
        self, cur: Any, payload: TrackingCollectRequest, now: datetime
    ) -> None:
        """Upsert the session, filling device/landing columns on first sight."""
        landing_url = clean_url(
            (payload.landing.url if payload.landing else None) or payload.page.url,
            strip_touch_params=True,
        )
        referrer = clean_url(
            (payload.landing.ref if payload.landing else None) or payload.page.referrer
        )
        device = payload.device

        await cur.execute(
            """
            INSERT INTO tracking_sessions (
                id, visitor_id, started_at, last_activity_at,
                landing_url, initial_referrer_url,
                device_type, browser_family, os_family
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE
            SET last_activity_at = GREATEST(
                    tracking_sessions.last_activity_at, EXCLUDED.last_activity_at
                ),
                landing_url = COALESCE(tracking_sessions.landing_url, EXCLUDED.landing_url),
                initial_referrer_url = COALESCE(
                    tracking_sessions.initial_referrer_url, EXCLUDED.initial_referrer_url
                ),
                device_type = COALESCE(tracking_sessions.device_type, EXCLUDED.device_type),
                browser_family = COALESCE(
                    tracking_sessions.browser_family, EXCLUDED.browser_family
                ),
                os_family = COALESCE(tracking_sessions.os_family, EXCLUDED.os_family)
            """,
            (
                payload.session_id,
                payload.visitor_id,
                now,
                now,
                landing_url,
                referrer,
                _clean_text(device.type if device else None, 24),
                _clean_text(device.browser if device else None, 80),
                _clean_text(device.os if device else None, 80),
            ),
        )

    async def _record_landing_touch(
        self, cur: Any, session_id: Any, landing: TrackingLanding, now: datetime
    ) -> None:
        """Store the session's first touch exactly once.

        The ``NOT EXISTS`` guard is the idempotency key: ``track.js`` sends the
        landing record once per session, but a replayed beacon (or a second
        flush after a failed one) must not create a second touch.
        """
        classification = classify_touch(landing.model_dump())
        source, channel = classification.source, classification.channel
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
            """,
            (
                session_id,
                now,
                source[:80],
                channel[:80],
                _clean_text(landing.utm_source, 255),
                _clean_text(landing.utm_medium, 255),
                _clean_text(landing.utm_campaign, 500),
                _clean_text(landing.utm_id, 255),
                _clean_text(landing.utm_term, 255),
                _clean_text(landing.utm_content, 255),
                _clean_text(landing.gclid, 2048),
                _clean_text(landing.gbraid, 2048),
                _clean_text(landing.wbraid, 2048),
                _clean_text(landing.gad_source, 80),
                _clean_text(landing.fbclid, 2048),
                clean_url(landing.url, strip_touch_params=True),
                clean_url(landing.ref),
                session_id,
            ),
        )

    async def _upsert_page_view(
        self,
        cur: Any,
        payload: TrackingCollectRequest,
        event: TrackingEventIn,
        now: datetime,
    ) -> bool:
        """Insert a page view, or close the one an earlier batch opened."""
        page_view_id = event.id or payload.page_view_id
        path = _clean_text(event.path, 512) or _clean_text(payload.page.path, 512)
        if page_view_id is None or not path:
            return False

        started_at = _clamp_time(event.started_at, now)
        ended_at = _clamp_time(event.ended_at, now) if event.ended_at else None
        if ended_at is not None and ended_at < started_at:
            ended_at = started_at

        await cur.execute(
            """
            INSERT INTO tracking_page_views (
                id, session_id, page_path, page_url, page_title,
                started_at, ended_at, active_duration_ms, max_scroll_pct
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE
            SET ended_at = COALESCE(EXCLUDED.ended_at, tracking_page_views.ended_at),
                active_duration_ms = GREATEST(
                    tracking_page_views.active_duration_ms, EXCLUDED.active_duration_ms
                ),
                max_scroll_pct = GREATEST(
                    tracking_page_views.max_scroll_pct, EXCLUDED.max_scroll_pct
                ),
                page_title = COALESCE(tracking_page_views.page_title, EXCLUDED.page_title)
            """,
            (
                page_view_id,
                payload.session_id,
                path,
                clean_url(event.url or payload.page.url),
                _clean_text(event.title or payload.page.title, 500),
                started_at,
                ended_at,
                event.active_duration_ms or 0,
                event.max_scroll_pct or 0,
            ),
        )
        return True

    async def _insert_event(
        self,
        cur: Any,
        payload: TrackingCollectRequest,
        event: TrackingEventIn,
        now: datetime,
    ) -> bool:
        """Append one named behavioural event.

        ``page_view_id`` is resolved with a subselect scoped to the same
        session, so a stale or foreign id becomes NULL instead of a foreign-key
        error that would roll back the whole batch.
        """
        name = _clean_text(event.name, 100)
        if not name:
            return False

        properties = _clean_properties(event.properties)
        element_key = _clean_text(event.properties.get("element_key"), 160)

        await cur.execute(
            """
            INSERT INTO tracking_events (
                session_id, page_view_id, event_type, element_key, occurred_at, properties
            )
            VALUES (
                %s,
                (SELECT id FROM tracking_page_views WHERE id = %s AND session_id = %s),
                %s, %s, %s, %s
            )
            """,
            (
                payload.session_id,
                payload.page_view_id,
                payload.session_id,
                name,
                element_key,
                _clamp_time(event.occurred_at, now),
                Jsonb(properties),
            ),
        )
        return True

    # --------------------------------------------------------------- consent

    async def record_consent(self, payload: ConsentRecordRequest) -> Dict[str, Any]:
        """Append one consent decision.

        When analytics was granted the visitor/session rows are ensured first:
        the script posts the decision immediately, while the page-view batch is
        still sitting on an idle callback, so the referencing rows may not exist
        yet. A rejection is written with NULL ids by design.
        """
        now = _clamp_time(payload.recorded_at, _now())
        visitor_id = payload.visitor_id if payload.analytics_allowed else None
        session_id = payload.session_id if payload.analytics_allowed else None

        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                if visitor_id is not None:
                    await self._touch_visitor(cur, visitor_id, now)
                if session_id is not None and visitor_id is not None:
                    await cur.execute(
                        """
                        INSERT INTO tracking_sessions (id, visitor_id, started_at, last_activity_at)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE
                        SET last_activity_at = GREATEST(
                                tracking_sessions.last_activity_at, EXCLUDED.last_activity_at
                            )
                        """,
                        (session_id, visitor_id, now, now),
                    )

                # A retried beacon re-posts the same decision: collapse an
                # identical row inside a short window instead of stacking the
                # append-only history.
                await cur.execute(
                    """
                    INSERT INTO tracking_consent_events (
                        visitor_id, session_id,
                        analytics_allowed, personalization_allowed,
                        ads_storage_allowed, ad_user_data_allowed,
                        ad_personalization_allowed,
                        consent_source, notice_version, recorded_at
                    )
                    SELECT %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    WHERE NOT EXISTS (
                        SELECT 1 FROM tracking_consent_events
                        WHERE visitor_id IS NOT DISTINCT FROM %s
                          AND session_id IS NOT DISTINCT FROM %s
                          AND analytics_allowed = %s
                          AND personalization_allowed = %s
                          AND ads_storage_allowed = %s
                          AND ad_user_data_allowed = %s
                          AND ad_personalization_allowed = %s
                          AND recorded_at > now() - interval '10 seconds'
                    )
                    """,
                    (
                        visitor_id,
                        session_id,
                        payload.analytics_allowed,
                        payload.personalization_allowed,
                        payload.ads_storage_allowed,
                        payload.ad_user_data_allowed,
                        payload.ad_personalization_allowed,
                        _clean_text(payload.source, 80) or "sialtrack",
                        _clean_text(payload.notice_version, 80),
                        now,
                        visitor_id,
                        session_id,
                        payload.analytics_allowed,
                        payload.personalization_allowed,
                        payload.ads_storage_allowed,
                        payload.ad_user_data_allowed,
                        payload.ad_personalization_allowed,
                    ),
                )
            await conn.commit()

        logger.info(
            "Consent recorded: analytics=%s ads_storage=%s source=%s",
            payload.analytics_allowed,
            payload.ads_storage_allowed,
            payload.source,
        )
        return {"received": True, "recorded": True}


_tracking_service: Optional[TrackingService] = None


def get_tracking_service() -> TrackingService:
    """Return the process-wide tracking service."""
    global _tracking_service
    if _tracking_service is None:
        _tracking_service = TrackingService()
    return _tracking_service

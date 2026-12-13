"""The calendar, as the wizard sees it.

Calendly is the only source of truth for slots (decision D1): this service asks
it for a window, groups nothing, and hands the visitor's browser a flat list of
UTC instants that the client buckets into London dates. Two constraints shape the
implementation and are encoded rather than rediscovered:

* a window is at most 31 days and its ``start_time`` must be strictly in the
  future (the client clamps it), so the wizard pages by fortnight;
* there is no keyset pagination, so one request is one window — which is exactly
  why a 45-second in-process cache is worth having: every visitor on the same
  fortnight shares one upstream read, and the diary cannot go stale by more than
  a minute.

The cache is per process and keyed by ``(from_date, days)``, not by meeting
method, because all three methods book the same event type. It is a read-through
cache of an external read: nothing here is authoritative, and any failure to
reach Calendly is reported as ``503 CALENDAR_UNAVAILABLE`` with a ``Retry-After``
so the wizard can show the fallback link instead of an empty diary.
"""

from __future__ import annotations

import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import BusinessLogicException, ErrorCode
from backend.libs.common.logging import get_logger
from backend.libs.integrations.calendly.client import (
    CalendlyAuthError,
    CalendlyClient,
    CalendlyError,
    CalendlyRateLimitError,
    CalendlyUnavailableError,
    CalendlyValidationError,
    MAX_AVAILABILITY_DAYS,
)
from backend.services.booking.src.domain import refs

logger = get_logger(__name__)

MIN_DAYS = 1

# Retry hint when the calendar cannot be read. Short enough that a visitor waits,
# long enough that a Calendly hiccup is not hit by the retry.
RETRY_AFTER_SECONDS = "30"

# (from_date, days) -> (monotonic expiry, payload). Module-level because the
# service is instantiated per request; the diary is shared state by design.
_CACHE: Dict[Tuple[date, int], Tuple[float, Dict[str, Any]]] = {}


def _unavailable(message: str) -> BusinessLogicException:
    return BusinessLogicException(
        message,
        error_code=ErrorCode.CALENDAR_UNAVAILABLE,
        http_status=503,
        headers={"Retry-After": RETRY_AFTER_SECONDS},
    )


def _zone() -> ZoneInfo:
    try:
        return ZoneInfo(refs.timezone())
    except Exception:  # pragma: no cover - tzdata missing on a bare host
        logger.warning("booking.timezone_unavailable: falling back to UTC")
        return ZoneInfo("UTC")


def to_iso_z(value: datetime) -> str:
    """UTC instant in the ``2026-12-15T14:30:00Z`` shape the browser expects."""
    return value.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_midnight_utc(day: date) -> datetime:
    """The UTC instant of midnight on ``day`` in the wizard's zone.

    Slots are London wall-clock times, so a window has to start at a London
    midnight — otherwise the first hour of a BST day falls outside the window
    and the wizard renders an empty morning.
    """
    return datetime.combine(day, dtime.min, tzinfo=_zone()).astimezone(timezone.utc)


class AvailabilityService:
    """Reads the calendar and caches each window for a few seconds."""

    def __init__(self, client: Optional[CalendlyClient] = None) -> None:
        self._client = client

    # ---------------------------------------------------------------- setup --

    def _calendar(self) -> CalendlyClient:
        if self._client is None:
            self._client = CalendlyClient()
        return self._client

    def _settings(self):
        return get_config().calendly

    def _window(self, from_date: date, days: int) -> Tuple[datetime, datetime]:
        start = local_midnight_utc(from_date)
        end = local_midnight_utc(from_date + timedelta(days=days))
        if end <= start:  # defensive: a zero-day window is a configuration bug
            end = start + timedelta(days=MIN_DAYS)
        return start, end

    # ------------------------------------------------------------- the read --

    async def availability(self, from_date: Optional[date] = None, days: int = 14) -> Dict[str, Any]:
        """Slots in one window, cached for ``availability_ttl_seconds``.

        ``from_date`` defaults to today in the wizard's zone. ``days`` is clamped
        to Calendly's 31-day ceiling rather than rejected: a stale client asking
        for a month should still get a diary.
        """
        settings = self._settings()
        zone_today = datetime.now(_zone()).date()
        start_day = from_date or zone_today
        if start_day < zone_today:
            # A past date is a stale tab, not an error worth showing: answer the
            # current diary so the visitor can still pick something.
            start_day = zone_today
        span = max(MIN_DAYS, min(int(days or 0), MAX_AVAILABILITY_DAYS))

        key = (start_day, span)
        cached = _CACHE.get(key)
        now = time.monotonic()
        if cached and cached[0] > now:
            return cached[1]

        start, end = self._window(start_day, span)
        slots = await self._fetch(start, end)

        payload: Dict[str, Any] = {
            "event_type": settings.event_type_uri,
            "duration_minutes": settings.duration_minutes,
            "timezone": refs.timezone(),
            "slots": slots,
            "cached_at": datetime.now(timezone.utc),
        }
        _CACHE[key] = (now + max(1, settings.availability_ttl_seconds), payload)
        return payload

    async def _fetch(self, start: datetime, end: datetime) -> List[str]:
        try:
            raw = await self._calendar().get_available_times(start, end)
        except CalendlyRateLimitError as exc:
            logger.warning("booking.availability_rate_limited: %s", exc.message)
            raise _unavailable("The diary is busy right now. Please try again in a moment.")
        except CalendlyUnavailableError as exc:
            logger.warning("booking.availability_unavailable: %s", exc.message)
            raise _unavailable("The diary is temporarily unavailable. Please try again shortly.")
        except CalendlyAuthError as exc:
            # Our credential, not the visitor's problem: log loudly, answer 503.
            logger.error("booking.availability_auth_failed: %s", exc.message)
            raise _unavailable("Online booking is temporarily unavailable. Please call us instead.")
        except CalendlyValidationError as exc:
            # A window Calendly refuses means we asked wrongly: still a 503, but
            # the log must carry the reason we coded against.
            logger.error("booking.availability_rejected: %s", exc.message)
            raise _unavailable("Online booking is temporarily unavailable. Please call us instead.")
        except CalendlyError as exc:  # pragma: no cover - last-resort guard
            logger.error("booking.availability_failed: %s", exc.message)
            raise _unavailable("Online booking is temporarily unavailable. Please call us instead.")

        # Calendly returns the same instant once per available location; the
        # wizard offers times, so duplicates are collapsed here.
        seen = set()
        slots: List[str] = []
        for value in raw or []:
            try:
                instant = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            except ValueError:
                logger.warning("booking.availability_bad_instant: %r", value)
                continue
            iso = to_iso_z(instant)
            if iso not in seen:
                seen.add(iso)
                slots.append(iso)
        slots.sort()
        return slots

    # --------------------------------------------------------- slot checking --

    async def is_free(self, slot_start: datetime) -> bool:
        """True when Calendly still offers this instant.

        Used before saving a draft (so the visitor learns early) and again at
        confirm (so a slot taken meanwhile answers ``409 SLOT_UNAVAILABLE``
        rather than failing inside Calendly's write).
        """
        slot = slot_start.astimezone(timezone.utc)
        payload = await self.availability(slot.astimezone(_zone()).date(), MIN_DAYS)
        return to_iso_z(slot) in set(payload["slots"])

    def invalidate(self) -> None:
        """Drop every cached window.

        Called after a booking succeeds: the instants we just took are still in
        the cached payloads, and the next visitor must not be offered them.
        """
        _CACHE.clear()


_service: Optional[AvailabilityService] = None


def get_availability_service() -> AvailabilityService:
    """Process-wide instance so the cache outlives a single request."""
    global _service
    if _service is None:
        _service = AvailabilityService()
    return _service


__all__ = [
    "AvailabilityService",
    "MIN_DAYS",
    "get_availability_service",
    "local_midnight_utc",
    "to_iso_z",
]

"""The diary is a cache in front of Calendly, and it must fail honestly.

The cache exists because there is no keyset pagination upstream: one window is
one request, so every visitor on the same fortnight shares one read. These tests
pin the three things that makes true — the 31-day ceiling, the TTL, and the
``503 CALENDAR_UNAVAILABLE`` a broken calendar answers instead of an empty day.
"""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from backend.libs.common.exceptions import BusinessLogicException, ErrorCode
from backend.libs.integrations.calendly.client import (
    CalendlyAuthError,
    CalendlyUnavailableError,
    MAX_AVAILABILITY_DAYS,
)
from backend.services.booking.src.services import availability_service
from backend.services.booking.src.services.availability_service import AvailabilityService

ZONE = ZoneInfo("Europe/London")

# Every test here awaits the service; the repo runs pytest-asyncio in strict
# mode, so the module is marked once rather than case by case.
pytestmark = pytest.mark.asyncio


class FakeCalendar:
    """Records every window it is asked for and answers a fixed slot list."""

    def __init__(self, slots=None, error=None) -> None:
        self.calls = []
        self.slots = slots if slots is not None else []
        self.error = error

    async def get_available_times(self, start, end, event_type_uri=None):
        self.calls.append((start, end))
        if self.error is not None:
            raise self.error
        return list(self.slots)


@pytest.fixture(autouse=True)
def _clean_cache():
    availability_service._CACHE.clear()
    yield
    availability_service._CACHE.clear()


def _today() -> date:
    return datetime.now(ZONE).date()


def _slot(day: date, hour: int = 10) -> str:
    return datetime.combine(day, time(hour=hour), tzinfo=ZONE).astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


async def test_a_window_longer_than_calendly_allows_is_clamped() -> None:
    calendar = FakeCalendar()
    service = AvailabilityService(client=calendar)

    await service.availability(_today(), days=90)

    start, end = calendar.calls[0]
    assert end - start == timedelta(days=MAX_AVAILABILITY_DAYS)


async def test_a_window_shorter_than_a_day_becomes_one_day() -> None:
    calendar = FakeCalendar()
    service = AvailabilityService(client=calendar)

    await service.availability(_today(), days=0)

    start, end = calendar.calls[0]
    assert end - start == timedelta(days=1)


async def test_the_window_starts_at_london_midnight() -> None:
    calendar = FakeCalendar()
    service = AvailabilityService(client=calendar)

    await service.availability(_today() + timedelta(days=2), days=1)

    start, _ = calendar.calls[0]
    assert start == datetime.combine(
        _today() + timedelta(days=2), time.min, tzinfo=ZONE
    ).astimezone(timezone.utc)


async def test_a_stale_from_date_is_answered_with_today() -> None:
    calendar = FakeCalendar()
    service = AvailabilityService(client=calendar)

    await service.availability(_today() - timedelta(days=30), days=1)

    start, _ = calendar.calls[0]
    assert start == datetime.combine(_today(), time.min, tzinfo=ZONE).astimezone(timezone.utc)


async def test_the_same_window_is_read_once() -> None:
    calendar = FakeCalendar()
    service = AvailabilityService(client=calendar)

    first = await service.availability(_today(), days=14)
    second = await service.availability(_today(), days=14)

    assert len(calendar.calls) == 1
    assert first["slots"] == second["slots"]


async def test_an_expired_entry_is_read_again() -> None:
    calendar = FakeCalendar()
    service = AvailabilityService(client=calendar)

    await service.availability(_today(), days=14)
    key = (_today(), 14)
    expiry, payload = availability_service._CACHE[key]
    availability_service._CACHE[key] = (0.0, payload)
    await service.availability(_today(), days=14)

    assert expiry > 0
    assert len(calendar.calls) == 2


async def test_a_booking_drops_every_cached_window() -> None:
    calendar = FakeCalendar()
    service = AvailabilityService(client=calendar)

    await service.availability(_today(), days=14)
    service.invalidate()
    await service.availability(_today(), days=14)

    assert len(calendar.calls) == 2


async def test_duplicate_instants_are_collapsed_and_sorted() -> None:
    day = _today() + timedelta(days=1)
    calendar = FakeCalendar(slots=[_slot(day, 14), _slot(day, 9), _slot(day, 14)])
    service = AvailabilityService(client=calendar)

    payload = await service.availability(day, days=1)

    assert payload["slots"] == [_slot(day, 9), _slot(day, 14)]
    assert payload["timezone"] == "Europe/London"


@pytest.mark.parametrize(
    "error",
    [
        CalendlyUnavailableError("calendly is down"),
        CalendlyAuthError("token rejected"),
    ],
)
async def test_a_broken_calendar_answers_503_with_a_retry_hint(error) -> None:
    service = AvailabilityService(client=FakeCalendar(error=error))

    with pytest.raises(BusinessLogicException) as raised:
        await service.availability(_today(), days=1)

    assert raised.value.error_code == ErrorCode.CALENDAR_UNAVAILABLE
    assert raised.value.http_status == 503
    assert raised.value.headers["Retry-After"] == availability_service.RETRY_AFTER_SECONDS


async def test_is_free_checks_only_the_slots_london_date() -> None:
    day = _today() + timedelta(days=3)
    calendar = FakeCalendar(slots=[_slot(day, 10)])
    service = AvailabilityService(client=calendar)
    booked = datetime.combine(day, time(hour=10), tzinfo=ZONE)

    assert await service.is_free(booked) is True
    assert await service.is_free(booked + timedelta(hours=2)) is False
    # One window per date, however many instants are asked about.
    assert len(calendar.calls) == 1

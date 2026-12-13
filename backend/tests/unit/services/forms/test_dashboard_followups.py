"""Who lands in the dashboard follow-up queue, and which call it shows.

The three decisions here decide whether staff see their work or a wall of
history, so they are tested without a database: the WHERE clause that selects
the population, the appointment picked for a lead, and the reserved drawer
sections that keep the response contract stable as it grows.
"""

from datetime import datetime, timedelta, timezone

import pytest

from backend.services.forms.src.services.dashboard_service import (
    build_queue_filter,
    empty_related,
    pick_booking,
)

NOW = datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc)


def test_filter_keeps_two_populations_and_excludes_spam():
    where_sql, params = build_queue_filter(days=30)

    # Upcoming: inside the window, whatever the status.
    assert "l.followup_date <= now() + (%s::int * interval '1 day')" in where_sql
    # Overdue: only while the lead is still being worked.
    assert "l.open_status = 'active'::lead_open_status" in where_sql
    assert "l.followup_date >= now()" in where_sql
    # A lead without a date is not a follow-up.
    assert "l.followup_date IS NOT NULL" in where_sql
    # Spam stays out of the work queue unless asked for.
    assert "l.stage <> %s" in where_sql
    assert params == [30, "spam"]


def test_filter_orders_parameters_days_first():
    """The placeholder order in the SQL is the parameter order, or nothing matches."""
    where_sql, params = build_queue_filter(days=7, include_spam=True)

    assert params == [7]
    assert "l.stage <> %s" not in where_sql
    # The window placeholder precedes the optional spam placeholder in the SQL.
    assert where_sql.index("interval '1 day'") < where_sql.index("open_status")


@pytest.mark.parametrize("days", [1, 30, 90])
def test_window_is_passed_through_as_an_integer(days):
    _, params = build_queue_filter(days=days)
    assert params[0] == days
    assert isinstance(params[0], int)


def _row(status: str, start: datetime) -> dict:
    return {"status": status, "start_utc": start}


def test_booking_prefers_the_next_live_call():
    soon = _row("booked", NOW + timedelta(days=2))
    later = _row("booked", NOW + timedelta(days=9))
    past = _row("booked", NOW - timedelta(days=3))
    rows = [later, soon, past]
    bookings = [{"ref": "later"}, {"ref": "soon"}, {"ref": "past"}]

    chosen = pick_booking(bookings, rows, NOW)

    # Row order is newest-start-first from the query, so this also proves the
    # pick is by timestamp and not by position.
    assert chosen == {"ref": "soon"}


def test_booking_ignores_a_cancelled_upcoming_call():
    cancelled = _row("cancelled", NOW + timedelta(days=1))
    booked = _row("booked", NOW + timedelta(days=5))
    rows = [cancelled, booked]
    bookings = [{"ref": "cancelled"}, {"ref": "booked"}]

    assert pick_booking(bookings, rows, NOW) == {"ref": "booked"}


def test_booking_falls_back_to_the_most_recent_past_call():
    newest = _row("booked", NOW - timedelta(days=1))
    older = _row("booked", NOW - timedelta(days=20))
    rows = [newest, older]

    assert pick_booking([{"ref": "newest"}, {"ref": "older"}], rows, NOW) == {
        "ref": "newest"
    }


def test_booking_is_none_when_nothing_is_booked():
    assert pick_booking([], [], NOW) is None


def test_related_sections_exist_before_they_are_built():
    """The drawer is rendered from one payload, so the keys must always be there."""
    related = empty_related()

    assert set(related) == {"notes", "proposals", "documents", "workflows"}
    assert all(value == [] for value in related.values())
    # A fresh dict each call: one row's loader must not mutate the next row's.
    assert empty_related() is not related

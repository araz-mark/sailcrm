"""Leads and bookings list filters and their Redis cache keys.

The list boxes are the hottest staff reads, so the decisions that keep them
fast are tested without a database: the WHERE clauses every search branch
needs (and the trigram indexes migration 0017 adds behind them), the cache-key
normalisation that lets "Alex" and "alex " share an entry, and the cache-hit
path that skips the database entirely.
"""

from datetime import datetime, timezone

import pytest

from backend.services.booking.src.api.schemas import (
    ListBookingsResponse,
    PaginationMeta as BookingPaginationMeta,
)
from backend.services.booking.src.services import booking_service as booking_module
from backend.services.forms.src.api.schemas import (
    ListSubmissionsResponse,
    PaginationMeta as FormsPaginationMeta,
)
from backend.services.forms.src.services import submission_service as submission_module

NOW = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)


def test_lead_search_covers_full_name_practice_and_both_phones():
    where_sql, values = submission_module.build_submission_filter(
        search="Alex Shepherd"
    )

    # Every ILIKE branch has a trigram index behind it (migrations 0002/0017).
    assert "(fs.first_name || ' ' || fs.last_name) ILIKE %s" in where_sql
    assert "fs.practice_name ILIKE %s" in where_sql
    assert "fs.telephone ILIKE %s" in where_sql
    assert "fs.telephone_raw ILIKE %s" in where_sql
    patterns = [value for value in values if value == "%Alex Shepherd%"]
    assert len(patterns) == 7


def test_leads_filter_hides_spam_unless_asked():
    where_sql, values = submission_module.build_submission_filter()

    assert "l.stage <> %s" in where_sql
    assert values == ["spam"]

    where_sql, values = submission_module.build_submission_filter(include_spam=True)
    assert "l.stage <>" not in where_sql
    assert values == []


def test_blank_search_does_not_scan_every_column():
    where_sql, values = submission_module.build_submission_filter(search="   ")

    assert "ILIKE" not in where_sql
    assert values == ["spam"]


def test_booking_search_covers_ref_email_and_full_name():
    where_sql, values = booking_module.build_booking_filter(search="SIAL-261215")

    assert "b.booking_ref ILIKE %s" in where_sql
    assert "fs.email ILIKE %s" in where_sql
    assert "(fs.first_name || ' ' || fs.last_name) ILIKE %s" in where_sql
    assert values == ["%SIAL-261215%"] * 3


def test_booking_filter_window_is_ordered_and_exclusive_upper_bound():
    where_sql, values = booking_module.build_booking_filter(
        status="booked",
        date_from=NOW,
        date_to=NOW,
    )

    assert "b.status = %s" in where_sql
    assert "b.start_utc >= %s" in where_sql
    assert "b.start_utc < %s" in where_sql
    assert values == ["booked", NOW, NOW]


def test_submissions_cache_key_normalises_case_whitespace_and_tracks_revision():
    base = dict(
        page=1,
        page_size=10,
        form_key=None,
        stage=None,
        source_page=None,
        created_from=None,
        created_to=None,
        include_spam=False,
    )

    key = submission_module._submissions_cache_key(
        revision=3, search="Alex", **base
    )
    same = submission_module._submissions_cache_key(
        revision=3, search="  alex ", **base
    )
    other_page = submission_module._submissions_cache_key(
        revision=3, search="Alex", **{**base, "page": 2}
    )
    other_revision = submission_module._submissions_cache_key(
        revision=4, search="Alex", **base
    )

    assert key == same
    assert key != other_page
    assert key != other_revision


def test_bookings_cache_key_changes_with_sort_and_filters():
    base = dict(
        revision=1,
        status=None,
        method=None,
        profession=None,
        date_from=None,
        date_to=None,
        lead_id=None,
        search=None,
        page=1,
        page_size=10,
    )

    asc = booking_module._bookings_cache_key(sort="ASC", **base)
    desc = booking_module._bookings_cache_key(sort="DESC", **base)
    filtered = booking_module._bookings_cache_key(sort="ASC", **{**base, "status": "booked"})

    assert asc != desc
    assert asc != filtered


@pytest.mark.asyncio
async def test_submissions_cache_hit_skips_the_database(monkeypatch):
    cached = ListSubmissionsResponse(
        items=[],
        meta=FormsPaginationMeta(
            page=1,
            page_size=10,
            total_items=0,
            total_pages=0,
            has_next=False,
            has_prev=False,
        ),
    ).model_dump(mode="json")

    async def _revision():
        return 7

    async def _get_json(_key):
        return cached

    def _no_database(**_kwargs):
        raise AssertionError("cache hit must not touch the database")

    monkeypatch.setattr(submission_module, "current_revision", _revision)
    monkeypatch.setattr(submission_module.cache, "get_json", _get_json)
    monkeypatch.setattr(submission_module, "get_db_connection", _no_database)

    result = await submission_module.get_submission_service().list_submissions(
        page=1, page_size=10
    )

    assert result == cached


@pytest.mark.asyncio
async def test_bookings_cache_hit_skips_the_database(monkeypatch):
    cached = ListBookingsResponse(
        items=[],
        meta=BookingPaginationMeta(
            page=1,
            page_size=10,
            total_items=0,
            total_pages=0,
            has_next=False,
            has_prev=False,
        ),
    ).model_dump(mode="json")

    async def _revision():
        return 7

    async def _get_json(_key):
        return cached

    def _no_database(**_kwargs):
        raise AssertionError("cache hit must not touch the database")

    monkeypatch.setattr(booking_module, "current_revision", _revision)
    monkeypatch.setattr(booking_module.cache, "get_json", _get_json)
    monkeypatch.setattr(booking_module, "get_db_connection", _no_database)

    result = await booking_module.get_booking_service().list_bookings(
        page=1, page_size=10
    )

    assert result == cached

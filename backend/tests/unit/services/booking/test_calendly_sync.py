"""Calendly invitee normalisation: the facts the sync stores, without the DB.

Everything the webhook and the reconciliation sweep write comes from
``normalize_invitee``. These tests pin how a Calendly invitee (and its nested
scheduled event) becomes the row's start/end, location, status and cancellation
fields, including the reschedule pair the webhook delivers in either order.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import pytest

from backend.services.booking.src.services.calendly_sync_service import (
    event_uri_from_invitee,
    import_idempotency_key,
    invitee_name,
    meeting_method_from_location,
    normalize_invitee,
)

UTC = timezone.utc
INVITEE_URI = "https://api.calendly.com/scheduled_events/EV1/invitees/IN1"
EVENT_URI = "https://api.calendly.com/scheduled_events/EV1"
EVENT_TYPE_URI = "https://api.calendly.com/event_types/ET1"
OLD_URI = "https://api.calendly.com/scheduled_events/EV0/invitees/OLD"
NEW_URI = "https://api.calendly.com/scheduled_events/EV2/invitees/NEW"


def _invitee(**overrides: Any) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "uri": INVITEE_URI,
        "email": "Alex@Example.com",
        "name": "Alex Shepherd",
        "timezone": "Europe/London",
        "status": "active",
        "event": EVENT_URI,
        "cancel_url": "https://calendly.com/cancellations/tok",
        "reschedule_url": "https://calendly.com/reschedulings/tok",
        "scheduled_event": {
            "uri": EVENT_URI,
            "event_type": EVENT_TYPE_URI,
            "start_time": "2026-12-15T14:30:00Z",
            "end_time": "2026-12-15T15:00:00Z",
            "status": "active",
            "location": {
                "type": "zoom_conference",
                "join_url": "https://zoom.us/j/123",
            },
        },
    }
    data.update(overrides)
    return data


def test_normalize_flattens_a_booked_invitee_and_its_event() -> None:
    normalized = normalize_invitee(_invitee())

    assert normalized is not None
    assert normalized.invitee_uri == INVITEE_URI
    assert normalized.event_uri == EVENT_URI
    assert normalized.event_type_uri == EVENT_TYPE_URI
    assert normalized.email == "alex@example.com"
    assert (normalized.first_name, normalized.last_name) == ("Alex", "Shepherd")
    assert normalized.invitee_timezone == "Europe/London"
    assert normalized.start_utc == datetime(2026, 12, 15, 14, 30, tzinfo=UTC)
    assert normalized.end_utc == datetime(2026, 12, 15, 15, 0, tzinfo=UTC)
    assert normalized.meeting_method == "zoom"
    assert normalized.location_kind == "zoom_conference"
    assert normalized.join_url == "https://zoom.us/j/123"
    assert normalized.cancel_url == "https://calendly.com/cancellations/tok"
    assert normalized.reschedule_url == "https://calendly.com/reschedulings/tok"
    assert normalized.status == "booked"
    assert normalized.cancelled_at is None
    assert normalized.cancelled_by is None
    # The nested event is stored separately, never duplicated inside the invitee.
    assert "scheduled_event" not in normalized.raw_invitee
    assert normalized.raw_event["uri"] == EVENT_URI


def test_normalize_falls_back_for_missing_end_event_type_and_timezone() -> None:
    invitee = _invitee(timezone=None)
    invitee["scheduled_event"] = {
        "uri": EVENT_URI,
        "start_time": "2026-12-15T14:30:00Z",
    }

    normalized = normalize_invitee(
        invitee,
        default_event_type_uri=EVENT_TYPE_URI,
        default_timezone="Europe/London",
        default_duration_minutes=45,
    )

    assert normalized is not None
    assert normalized.event_type_uri == EVENT_TYPE_URI
    assert normalized.invitee_timezone == "Europe/London"
    assert normalized.end_utc == normalized.start_utc + timedelta(minutes=45)
    assert normalized.meeting_method == "phone"
    assert normalized.location_kind is None


def test_normalize_marks_a_rescheduled_cancellation_with_its_replacement() -> None:
    invitee = _invitee(
        status="canceled",
        rescheduled=True,
        old_invitee=OLD_URI,
        new_invitee=NEW_URI,
        cancellation={
            "created_at": "2026-12-14T09:00:00Z",
            "reason": "Time conflict",
            "canceler_type": "invitee",
            "canceled_by": "alex@example.com",
        },
    )

    normalized = normalize_invitee(invitee)

    assert normalized is not None
    assert normalized.status == "rescheduled"
    assert normalized.cancelled_at == datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    assert normalized.cancellation_reason == "Time conflict"
    assert normalized.cancelled_by == "invitee"
    assert normalized.previous_invitee_uri == OLD_URI
    assert normalized.next_invitee_uri == NEW_URI


@pytest.mark.parametrize(
    ("cancellation", "expected"),
    [
        (
            {"reason": "Host unavailable", "canceled_by": "Host Name"},
            "host",
        ),
        (
            {"reason": "Host unavailable", "canceler_type": "host"},
            "host",
        ),
        (
            {"reason": "Not needed", "canceled_by": "Alex Shepherd"},
            "invitee",
        ),
        (
            {"reason": "Not needed", "canceled_by": "alex@example.com"},
            "invitee",
        ),
    ],
)
def test_normalize_resolves_who_cancelled(cancellation: Dict[str, Any], expected: str) -> None:
    invitee = _invitee(status="canceled", cancellation=cancellation)

    normalized = normalize_invitee(invitee)

    assert normalized is not None
    assert normalized.status == "cancelled"
    assert normalized.cancelled_by == expected


def test_normalize_treats_a_cancelled_event_as_a_cancellation() -> None:
    invitee = _invitee()
    invitee["scheduled_event"] = {
        **invitee["scheduled_event"],
        "status": "canceled",
        "cancellation": {"reason": "Event canceled"},
    }

    normalized = normalize_invitee(invitee)

    assert normalized is not None
    assert normalized.status == "cancelled"
    assert normalized.cancellation_reason == "Event canceled"


def test_normalize_treats_a_plain_string_location_as_custom_phone() -> None:
    invitee = _invitee()
    invitee["scheduled_event"] = {
        **invitee["scheduled_event"],
        "location": "Phone call: 0161 000 0000",
    }

    normalized = normalize_invitee(invitee)

    assert normalized is not None
    assert normalized.meeting_method == "phone"
    assert normalized.location_kind == "custom"
    assert normalized.location_value == "Phone call: 0161 000 0000"


@pytest.mark.parametrize(
    "overrides",
    [
        {"uri": None},
        {"email": ""},
        {"scheduled_event": {"uri": EVENT_URI, "event_type": EVENT_TYPE_URI}},
    ],
)
def test_normalize_skips_incomplete_payloads(overrides: Dict[str, Any]) -> None:
    invitee = _invitee(**overrides)

    assert normalize_invitee(invitee) is None


def test_normalize_requires_an_event_type_without_a_default() -> None:
    invitee = _invitee()
    invitee["scheduled_event"] = {
        key: value
        for key, value in invitee["scheduled_event"].items()
        if key != "event_type"
    }

    assert normalize_invitee(invitee) is None
    assert normalize_invitee(invitee, default_event_type_uri=EVENT_TYPE_URI) is not None


# ------------------------------------------------------------------ helpers --


def test_invitee_name_prefers_split_fields_and_falls_back_to_name() -> None:
    assert invitee_name({"first_name": "Sam", "last_name": "Visitor"}) == ("Sam", "Visitor")
    assert invitee_name({"name": "  Sam   Visitor "}) == ("Sam", "Visitor")
    assert invitee_name({"name": "Cher"}) == ("Cher", "")
    long_name = "x" * 150
    assert invitee_name({"first_name": long_name, "last_name": long_name}) == (
        "x" * 100,
        "x" * 100,
    )


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        ({"type": "zoom_conference"}, "zoom"),
        ({"type": "microsoft_teams_conference"}, "teams"),
        ({"kind": "inbound_call"}, "phone"),
        ({"location_type": "custom"}, "phone"),
        ({}, "phone"),
    ],
)
def test_meeting_method_from_location(location: Dict[str, Any], expected: str) -> None:
    assert meeting_method_from_location(location) == expected


def test_event_uri_from_invitee_strips_the_invitee_suffix() -> None:
    assert event_uri_from_invitee(INVITEE_URI) == EVENT_URI
    assert event_uri_from_invitee(EVENT_URI) is None
    assert event_uri_from_invitee(None) is None


def test_import_idempotency_key_is_stable_bounded_and_distinct() -> None:
    first = import_idempotency_key(INVITEE_URI)

    assert first == import_idempotency_key(INVITEE_URI)
    assert first.startswith("calendly:")
    assert len(first) <= 57
    assert first != import_idempotency_key(NEW_URI)

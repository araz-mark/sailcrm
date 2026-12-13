"""Calendly adapter: the two API quirks that cost a round of debugging.

``event_type_available_times`` refused every window until the start time was
pushed into the future, and ``outbound_call`` silently became a location kind we
can never satisfy from ``POST /invitees``. Both are pinned here so a later
refactor cannot quietly reintroduce them.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import httpx
import pytest

from backend.libs.common.config import CalendlyConfig
from backend.libs.integrations.calendly.client import (
    CalendlyClient,
    CalendlyValidationError,
    _utc_iso,
    location_for_method,
)


def _config(**overrides: Any) -> CalendlyConfig:
    values: Dict[str, Any] = {
        "enabled": True,
        "api_token": "test-token",
        "event_type_uri": "https://api.calendly.com/event_types/TEST",
        "duration_minutes": 30,
        "timezone": "Europe/London",
        "location_zoom": "zoom_conference",
        "location_teams": "microsoft_teams_conference",
        "location_phone": "",
        "location_phone_value": "",
    }
    values.update(overrides)
    return CalendlyConfig(**values)


def _client(handler, config: CalendlyConfig) -> CalendlyClient:
    transport = httpx.MockTransport(handler)
    return CalendlyClient(config, http_client=httpx.AsyncClient(transport=transport))


def test_location_for_method_maps_the_two_conference_kinds() -> None:
    config = _config()

    assert location_for_method("zoom", config) == {"kind": "zoom_conference"}
    assert location_for_method("teams", config) == {"kind": "microsoft_teams_conference"}


def test_location_for_method_is_none_when_the_phone_kind_is_unset() -> None:
    assert location_for_method("phone", _config()) is None


def test_location_for_method_rejects_outbound_call() -> None:
    """Calendly dials the invitee's number, which POST /invitees cannot supply."""

    config = _config(location_phone="outbound_call", location_phone_value="+441610000000")

    assert location_for_method("phone", config) is None


def test_location_for_method_carries_the_number_for_an_inbound_call() -> None:
    config = _config(location_phone="inbound_call", location_phone_value="+441610000000")

    assert location_for_method("phone", config) == {
        "kind": "inbound_call",
        "location": "+441610000000",
    }


def test_utc_iso_drops_microseconds_and_uses_zulu() -> None:
    moment = datetime(2026, 12, 10, 15, 53, 17, 345143, tzinfo=timezone.utc)

    assert _utc_iso(moment) == "2026-12-10T15:53:17Z"


@pytest.mark.asyncio
async def test_available_times_never_send_a_past_start() -> None:
    seen: List[Dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"collection": []})

    client = _client(handler, _config())
    try:
        await client.get_available_times(
            datetime.now(timezone.utc) - timedelta(days=1),
            datetime.now(timezone.utc) + timedelta(days=5),
        )
    finally:
        await client.aclose()

    start = datetime.fromisoformat(seen[0]["start_time"].replace("Z", "+00:00"))
    assert start > datetime.now(timezone.utc)


@pytest.mark.asyncio
async def test_available_times_keeps_only_bookable_slots() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "collection": [
                    {"start_time": "2026-12-11T12:00:00Z", "status": "available", "invitees_count": 0},
                    {"start_time": "2026-12-11T12:30:00Z", "status": "canceled", "invitees_count": 0},
                    {"start_time": "2026-12-11T13:00:00Z", "status": "available", "invitees_count": 1},
                    {"start_time": "2026-12-11T11:30:00Z", "status": "available", "invitees_count": 0},
                    {"start_time": "2026-12-11T11:30:00Z", "status": "available", "invitees_count": 0},
                ]
            },
        )

    client = _client(handler, _config())
    try:
        slots = await client.get_available_times(
            datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(days=1)
        )
    finally:
        await client.aclose()

    assert slots == ["2026-12-11T11:30:00Z", "2026-12-11T12:00:00Z"]


@pytest.mark.asyncio
async def test_available_times_refuses_a_window_over_31_days() -> None:
    client = _client(lambda request: httpx.Response(200, json={}), _config())
    try:
        with pytest.raises(CalendlyValidationError):
            await client.get_available_times(
                datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(days=32)
            )
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_create_invitee_omits_location_when_the_method_is_unmapped() -> None:
    bodies: List[Dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        bodies.append(json.loads(request.content))
        return httpx.Response(201, json={"resource": {"uri": "https://api.calendly.com/invitees/1"}})

    client = _client(handler, _config())
    try:
        await client.create_invitee(
            start_time="2026-12-11T12:00:00Z",
            email="visitor@example.com",
            name="Sam Visitor",
        )
    finally:
        await client.aclose()

    assert "location" not in bodies[0]
    assert bodies[0]["event_type"] == "https://api.calendly.com/event_types/TEST"
    assert bodies[0]["invitee"]["email"] == "visitor@example.com"


@pytest.mark.asyncio
async def test_create_invitee_sends_the_location_it_was_given() -> None:
    bodies: List[Dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        bodies.append(json.loads(request.content))
        return httpx.Response(201, json={"resource": {"uri": "https://api.calendly.com/invitees/1"}})

    client = _client(handler, _config())
    try:
        await client.create_invitee(
            start_time="2026-12-11T12:00:00Z",
            email="visitor@example.com",
            location={"kind": "zoom_conference"},
        )
    finally:
        await client.aclose()

    assert bodies[0]["location"] == {"kind": "zoom_conference"}

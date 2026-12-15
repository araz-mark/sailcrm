"""Calendly webhook plumbing: signature verification and subscription admin.

The signature header is the only thing standing between a public callback URL
and the staff diary, so the happy path and the replay/tamper failures are
pinned here alongside the client methods the setup script drives.
"""

import hashlib
import hmac
import json
from typing import Any, Dict, List

import httpx
import pytest

from backend.libs.common.config import CalendlyConfig
from backend.libs.integrations.calendly import (
    CalendlyClient,
    CalendlyConflictError,
    parse_signature_header,
    verify_signature,
)

ORG = "https://api.calendly.com/organizations/ORG1"
KEY = "test-signing-key-with-enough-entropy"
URL = "https://api.sial-accountants.co.uk/api/v1/webhooks/calendly"


def _digest(key: str, timestamp: int, body: bytes) -> str:
    return hmac.new(
        key.encode("utf-8"), f"{timestamp}.".encode("utf-8") + body, hashlib.sha256
    ).hexdigest()


def _sign(key: str, timestamp: int, body: bytes) -> str:
    return f"t={timestamp},v1={_digest(key, timestamp, body)}"


def _config(**overrides: Any) -> CalendlyConfig:
    values: Dict[str, Any] = {
        "enabled": True,
        "api_token": "test-token",
        "organization_uri": ORG,
        "event_type_uri": "https://api.calendly.com/event_types/TEST",
        "webhook_url": URL,
        "webhook_signing_key": KEY,
    }
    values.update(overrides)
    return CalendlyConfig(**values)


def _client(handler, config: CalendlyConfig) -> CalendlyClient:
    transport = httpx.MockTransport(handler)
    return CalendlyClient(config, http_client=httpx.AsyncClient(transport=transport))


# --------------------------------------------------------------- signatures --


def test_signature_header_parses_timestamp_and_every_digest() -> None:
    timestamp, signatures = parse_signature_header("t=1734180000, v1=abc123, V1=DEF456")

    assert timestamp == 1734180000
    assert signatures == ["abc123", "def456"]


def test_signature_header_rejects_a_non_numeric_timestamp() -> None:
    assert parse_signature_header("t=soon,v1=abc") == (None, [])


def test_verify_signature_accepts_a_correctly_signed_body() -> None:
    body = b'{"event":"invitee.created","payload":{"uri":"x"}}'
    timestamp = 1_734_180_000

    assert verify_signature(KEY, _sign(KEY, timestamp, body), body, now=timestamp + 5)


def test_verify_signature_rejects_a_tampered_body_or_wrong_key() -> None:
    body = b'{"event":"invitee.created"}'
    header = _sign(KEY, 1_734_180_000, body)

    assert not verify_signature(KEY, header, body + b" ", now=1_734_180_000)
    assert not verify_signature("another-key", header, body, now=1_734_180_000)
    assert not verify_signature(KEY, header, body, now=1_734_180_000 + 301)
    assert not verify_signature("", header, body, now=1_734_180_000)
    assert not verify_signature(KEY, None, body, now=1_734_180_000)


def test_verify_signature_accepts_any_matching_digest_during_rotation() -> None:
    body = b'{"event":"invitee.canceled"}'
    timestamp = 1_734_180_000
    combined = (
        f"t={timestamp},v1={_digest('new-key', timestamp, body)},"
        f"v1={_digest(KEY, timestamp, body)}"
    )

    assert verify_signature(KEY, combined, body, now=timestamp)


# ----------------------------------------------------------- client webhook --


@pytest.mark.asyncio
async def test_create_webhook_subscription_sends_url_events_and_signing_key() -> None:
    seen: List[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            201,
            json={"resource": {"uri": "https://api.calendly.com/webhook_subscriptions/WS1"}},
        )

    client = _client(handler, _config())
    try:
        created = await client.create_webhook_subscription(
            url=URL,
            events=["invitee.created", "invitee.canceled"],
        )
    finally:
        await client.aclose()

    assert created["uri"] == "https://api.calendly.com/webhook_subscriptions/WS1"
    assert seen[0].method == "POST"
    assert seen[0].url.path == "/webhook_subscriptions"
    assert json.loads(seen[0].content) == {
        "url": URL,
        "events": ["invitee.created", "invitee.canceled"],
        "organization": ORG,
        "scope": "organization",
        "signing_key": KEY,
    }


@pytest.mark.asyncio
async def test_create_webhook_subscription_maps_409_to_conflict() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            409,
            json={"title": "Conflict", "message": "Webhook subscription already exists"},
        )

    client = _client(handler, _config())
    try:
        with pytest.raises(CalendlyConflictError) as caught:
            await client.create_webhook_subscription(url=URL, events=["invitee.created"])
    finally:
        await client.aclose()

    assert caught.value.status_code == 409
    assert caught.value.error_code == "CALENDLY_CONFLICT"


@pytest.mark.asyncio
async def test_list_webhook_subscriptions_follows_pagination() -> None:
    seen: List[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.params.get("page_token") == "p2":
            return httpx.Response(
                200,
                json={
                    "collection": [{"uri": "https://api.calendly.com/webhook_subscriptions/WS2"}],
                    "pagination": {},
                },
            )
        return httpx.Response(
            200,
            json={
                "collection": [{"uri": "https://api.calendly.com/webhook_subscriptions/WS1"}],
                "pagination": {"next_page_token": "p2"},
            },
        )

    client = _client(handler, _config())
    try:
        items = await client.list_webhook_subscriptions()
    finally:
        await client.aclose()

    assert [item["uri"] for item in items] == [
        "https://api.calendly.com/webhook_subscriptions/WS1",
        "https://api.calendly.com/webhook_subscriptions/WS2",
    ]
    assert seen[0].url.params["organization"] == ORG
    assert seen[0].url.params["scope"] == "organization"
    assert "page_token" not in seen[0].url.params
    assert seen[1].url.params["page_token"] == "p2"


@pytest.mark.asyncio
async def test_delete_webhook_subscription_issues_delete_on_the_uri() -> None:
    seen: List[httpx.Request] = []
    uri = "https://api.calendly.com/webhook_subscriptions/WS1"

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    client = _client(handler, _config())
    try:
        await client.delete_webhook_subscription(uri)
    finally:
        await client.aclose()

    assert seen[0].method == "DELETE"
    assert str(seen[0].url) == uri

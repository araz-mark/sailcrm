"""The public Calendly webhook endpoint, driven without HTTP or a database.

Trust in this route comes from the HMAC signature alone (there is no staff
session), and every failure has a distinct answer so Calendly knows whether to
retry: 401 for a bad signature, 400 for an unreadable envelope, 503 when the
delivery could not be stored. Each path is asserted against a fake request and
a fake sync service.
"""

import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest
from fastapi import BackgroundTasks

from backend.services.booking.src.api import webhook_routers
from backend.services.booking.src.api.webhook_routers import receive_calendly_webhook

pytestmark = pytest.mark.asyncio

KEY = "test-signing-key-with-enough-entropy"
ENDPOINT_URL = "https://api.sial-accountants.co.uk/api/v1/webhooks/calendly"


class FakeRequest:
    def __init__(self, body: bytes, headers: Optional[Dict[str, str]] = None) -> None:
        self._body = body
        self.headers = headers or {}

    async def body(self) -> bytes:
        return self._body


class FakeCalendlySettings:
    def __init__(self, *, signing_key: str = "") -> None:
        self.webhook_signing_key = signing_key
        self.webhook_url = ENDPOINT_URL

    @property
    def is_webhook_ready(self) -> bool:
        return bool(self.webhook_signing_key.strip())


class FakeSync:
    def __init__(self, *, event_id: Optional[str] = "row-1", error: Optional[Exception] = None) -> None:
        self.event_id = event_id
        self.error = error
        self.stored: list[tuple[str, Dict[str, Any]]] = []
        self.processed = 0

    async def store_webhook_event(self, event_type: str, payload: Dict[str, Any]) -> Optional[str]:
        self.stored.append((event_type, payload))
        if self.error is not None:
            raise self.error
        return self.event_id

    async def process_pending_webhook_events(self, *, limit: int = 25) -> int:
        self.processed += 1
        return 0


def _signature(body: bytes, timestamp: int = 1_734_180_000) -> str:
    digest = hmac.new(
        KEY.encode("utf-8"), f"{timestamp}.".encode("utf-8") + body, hashlib.sha256
    ).hexdigest()
    return f"t={timestamp},v1={digest}"


def _envelope(event: str = "invitee.created") -> bytes:
    return json.dumps(
        {
            "event": event,
            "payload": {"uri": "https://api.calendly.com/invitees/IN1"},
        }
    ).encode("utf-8")


def _install(monkeypatch: pytest.MonkeyPatch, *, settings, sync: FakeSync) -> None:
    monkeypatch.setattr(webhook_routers, "get_config", lambda: SimpleNamespace(calendly=settings))
    monkeypatch.setattr(webhook_routers, "get_calendly_sync_service", lambda: sync)


def _signed_request(body: bytes) -> FakeRequest:
    # verify_signature rejects timestamps outside the replay window, so sign
    # with the current clock rather than the fixed test timestamp.
    return FakeRequest(body, {"Calendly-Webhook-Signature": _signature(body, int(time.time()))})


async def test_disabled_webhook_answers_503(monkeypatch: pytest.MonkeyPatch) -> None:
    sync = FakeSync()
    _install(monkeypatch, settings=FakeCalendlySettings(signing_key=""), sync=sync)
    body = _envelope()

    response = await receive_calendly_webhook(_signed_request(body), BackgroundTasks())

    assert response.status_code == 503
    assert json.loads(response.body)["status"] == "disabled"
    assert sync.stored == []


async def test_invalid_signature_answers_401(monkeypatch: pytest.MonkeyPatch) -> None:
    sync = FakeSync()
    _install(monkeypatch, settings=FakeCalendlySettings(signing_key=KEY), sync=sync)
    body = _envelope()

    response = await receive_calendly_webhook(
        FakeRequest(
            body,
            {"Calendly-Webhook-Signature": _signature(body + b" ", int(time.time()))},
        ),
        BackgroundTasks(),
    )

    assert response.status_code == 401
    assert json.loads(response.body)["status"] == "unauthorized"
    assert sync.stored == []


async def test_valid_delivery_is_stored_and_acknowledged(monkeypatch: pytest.MonkeyPatch) -> None:
    sync = FakeSync(event_id="row-1")
    _install(monkeypatch, settings=FakeCalendlySettings(signing_key=KEY), sync=sync)
    body = _envelope()
    background = BackgroundTasks()

    response = await receive_calendly_webhook(_signed_request(body), background)

    assert response.status_code == 200
    assert json.loads(response.body) == {"status": "ok", "duplicate": False}
    assert sync.stored[0][0] == "invitee.created"
    assert sync.stored[0][1]["uri"] == "https://api.calendly.com/invitees/IN1"
    assert len(background.tasks) == 1

    await background()
    assert sync.processed == 1


async def test_duplicate_delivery_is_acknowledged_without_reprocessing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sync = FakeSync(event_id=None)
    _install(monkeypatch, settings=FakeCalendlySettings(signing_key=KEY), sync=sync)
    background = BackgroundTasks()

    response = await receive_calendly_webhook(_signed_request(_envelope()), background)

    assert response.status_code == 200
    assert json.loads(response.body) == {"status": "ok", "duplicate": True}
    assert background.tasks == []


async def test_malformed_json_answers_400(monkeypatch: pytest.MonkeyPatch) -> None:
    sync = FakeSync()
    _install(monkeypatch, settings=FakeCalendlySettings(signing_key=KEY), sync=sync)

    response = await receive_calendly_webhook(_signed_request(b"not-json"), BackgroundTasks())

    assert response.status_code == 400
    assert sync.stored == []


async def test_incomplete_envelope_answers_400(monkeypatch: pytest.MonkeyPatch) -> None:
    sync = FakeSync()
    _install(monkeypatch, settings=FakeCalendlySettings(signing_key=KEY), sync=sync)

    response = await receive_calendly_webhook(
        _signed_request(json.dumps({"event": "invitee.created"}).encode("utf-8")),
        BackgroundTasks(),
    )

    assert response.status_code == 400
    assert sync.stored == []


async def test_store_failure_answers_503_so_calendly_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sync = FakeSync(error=RuntimeError("database down"))
    _install(monkeypatch, settings=FakeCalendlySettings(signing_key=KEY), sync=sync)

    response = await receive_calendly_webhook(_signed_request(_envelope()), BackgroundTasks())

    assert response.status_code == 503
    assert json.loads(response.body)["status"] == "retry"

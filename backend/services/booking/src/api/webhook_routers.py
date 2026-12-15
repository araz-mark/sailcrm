"""Calendly webhook receiver.

Calendly POSTs every subscribed invitee event to ``/api/v1/webhooks/calendly``.
The handler verifies the ``Calendly-Webhook-Signature`` header against the raw
request body, stores the delivery in ``calendly_webhook_events`` and answers
``200`` before applying it: processing runs in a background task (and again in
the reconciliation sweep) so a slow database never makes Calendly retry a
delivery we already accepted.

The endpoint is outside the staff JWT surface — Calendly cannot log in — so its
trust comes entirely from the HMAC signature plus the exact-path rate limit and
CSRF allowlist entries the gateway owns.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, BackgroundTasks, Request, status
from fastapi.responses import JSONResponse

from backend.libs.common.config import get_config
from backend.libs.common.logging import get_logger
from backend.libs.integrations.calendly.webhooks import verify_signature
from backend.services.booking.src.services.calendly_sync_service import (
    get_calendly_sync_service,
)

logger = get_logger(__name__)

webhook_router = APIRouter(
    prefix="/api/v1/webhooks",
    tags=["Webhooks"],
    redirect_slashes=False,
)


def _envelope_error(message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"status": "invalid", "message": message},
    )


async def _drain_inbox() -> None:
    """Apply pending deliveries; failures are already recorded per row."""
    try:
        await get_calendly_sync_service().process_pending_webhook_events(limit=25)
    except Exception:  # noqa: BLE001 - background task must not raise
        logger.exception("calendly.webhook_background_failed")


@webhook_router.post(
    "/calendly",
    summary="Receive a Calendly webhook",
)
async def receive_calendly_webhook(
    request: Request,
    background: BackgroundTasks,
) -> JSONResponse:
    """Verify, persist and acknowledge one Calendly webhook delivery."""
    settings = get_config().calendly
    if not settings.is_webhook_ready:
        # No signing key means nothing can be trusted, and answering 200 would
        # silently drop deliveries.
        logger.warning("calendly.webhook_rejected_not_configured")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "disabled",
                "message": "Calendly webhooks are not configured.",
            },
        )

    raw = await request.body()
    signature = request.headers.get("Calendly-Webhook-Signature")
    if not verify_signature(settings.webhook_signing_key or "", signature, raw):
        logger.warning("calendly.webhook_signature_invalid")
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={
                "status": "unauthorized",
                "message": "Invalid webhook signature.",
            },
        )

    try:
        envelope: Optional[Any] = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        logger.warning("calendly.webhook_bad_json")
        return _envelope_error("Request body must be JSON.")
    if not isinstance(envelope, dict):
        return _envelope_error("Request body must be a JSON object.")

    event_type = str(envelope.get("event") or "").strip()
    payload = envelope.get("payload")
    if not event_type or not isinstance(payload, dict):
        return _envelope_error("Webhook envelope requires 'event' and 'payload'.")

    sync = get_calendly_sync_service()
    try:
        event_id = await sync.store_webhook_event(event_type, payload)
    except Exception:  # noqa: BLE001 - signal Calendly to retry
        logger.exception("calendly.webhook_store_failed: event=%s", event_type)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "retry", "message": "Could not store delivery."},
        )

    if event_id is not None:
        background.add_task(_drain_inbox)

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={"status": "ok", "duplicate": event_id is None},
    )

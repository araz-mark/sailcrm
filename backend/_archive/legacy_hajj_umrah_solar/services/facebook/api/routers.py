"""HTTP routes for Facebook Lead Ads via Make.com."""

from __future__ import annotations

import json
from typing import Any, Union
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.libs.auth.permissions import get_current_user
from backend.libs.common.logging import get_logger
from backend.services.facebook.api import schemas
from backend.services.facebook.services.make_service import (
    get_make_facebook_lead_service,
    MakeFacebookLeadService,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/facebook-leads", tags=["Facebook Leads"])


async def _parse_webhook_body(request: Request) -> Union[dict[str, Any], list[Any], None]:
    """Parse JSON or urlencoded webhook bodies from Make.com."""
    raw = await request.body()
    content_type = (request.headers.get("content-type") or "").lower()
    if not raw:
        return None

    stripped = raw.lstrip()
    looks_json = stripped[:1] in (b"{", b"[")
    if looks_json or "application/json" in content_type:
        try:
            return json.loads(raw.decode("utf-8-sig"))
        except json.JSONDecodeError as exc:
            logger.error(
                "facebook_leads.webhook.invalid_json content_type=%s err=%s preview=%s",
                content_type,
                exc,
                raw[:500].decode("utf-8", errors="replace"),
            )
            raise HTTPException(status_code=400, detail="Invalid JSON body") from exc

    if "application/x-www-form-urlencoded" in content_type or (
        not looks_json and b"=" in raw[:500]
    ):
        text = raw.decode("utf-8", errors="replace")
        qs = parse_qs(text, keep_blank_values=True)
        for key in ("payload", "data", "body", "json"):
            if key in qs and qs[key]:
                blob = qs[key][0]
                try:
                    return json.loads(blob)
                except json.JSONDecodeError:
                    return {"raw_form_field": key, "value": blob}
        return {key: values[0] if len(values) == 1 else values for key, values in qs.items()}

    logger.error(
        "facebook_leads.webhook.unrecognized_body content_type=%s preview=%s",
        content_type,
        raw[:500].decode("utf-8", errors="replace"),
    )
    raise HTTPException(
        status_code=415,
        detail="Unsupported webhook body; expected JSON or form payload",
    )


@router.get(
    "/webhook-info",
    response_model=schemas.FacebookLeadsWebhookInfoResponse,
    summary="Get Make.com webhook URL",
    description="Returns the tenant-specific webhook URL to register in Make.com.",
)
async def get_webhook_info(
    current_user: dict = Depends(get_current_user),
    service: MakeFacebookLeadService = Depends(get_make_facebook_lead_service),
) -> schemas.FacebookLeadsWebhookInfoResponse:
    """Return the copy-paste webhook URL for the authenticated tenant."""
    tenant_id = current_user["tenant_id"]
    return schemas.FacebookLeadsWebhookInfoResponse(
        webhook_url=service.get_webhook_url(tenant_id),
    )


@router.get(
    "/webhook",
    summary="Make.com webhook verification",
    description="Responds to GET verification pings so Make.com accepts the callback URL.",
)
async def webhook_verify(
    tenant_id: str = Query(..., min_length=1, description="Tenant identifier"),
) -> dict[str, str]:
    """Return 200 OK for webhook URL verification."""
    _ = tenant_id
    return {"status": "ok"}


@router.post(
    "/webhook",
    response_model=schemas.FacebookLeadsWebhookAckResponse,
    summary="Receive Facebook lead from Make.com",
    description=(
        "Public endpoint for Make.com scenarios. Logs the payload, extracts name/email/phone, "
        "maps lead type from the form name, and creates a CRM lead."
    ),
)
async def receive_webhook(
    request: Request,
    tenant_id: str = Query(..., min_length=1, description="Tenant identifier"),
    service: MakeFacebookLeadService = Depends(get_make_facebook_lead_service),
) -> schemas.FacebookLeadsWebhookAckResponse:
    """Process inbound Facebook lead data forwarded by Make.com."""
    payload = await _parse_webhook_body(request)
    if payload is None:
        logger.info("facebook_leads.webhook.empty_body tenant_id=%s", tenant_id)
        return schemas.FacebookLeadsWebhookAckResponse(
            status="ok",
            lead_created=False,
            note="Empty body ignored",
        )

    if isinstance(payload, list):
        last_result: dict[str, Any] = {"status": "ok", "lead_created": False}
        for item in payload:
            if isinstance(item, dict):
                last_result = await service.handle_webhook(tenant_id, item)
        return schemas.FacebookLeadsWebhookAckResponse(**last_result)

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook payload must be a JSON object")

    result = await service.handle_webhook(tenant_id, payload)
    return schemas.FacebookLeadsWebhookAckResponse(**result)

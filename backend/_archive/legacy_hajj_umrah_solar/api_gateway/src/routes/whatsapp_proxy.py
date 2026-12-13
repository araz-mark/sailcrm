"""
Proxy ``/api/v1/whatsapp/*`` to the standalone WhatsApp microservice.

Enable with ``SERVICE_WHATSAPP_PROXY_ENABLED=true`` on api-gateway when
``whatsapp-service`` runs as a separate Railway service.
"""

from __future__ import annotations

import os
from typing import Iterable

import httpx
from fastapi import APIRouter, Request, Response

from backend.libs.common.config import get_config
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

router = APIRouter()

_HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


def whatsapp_proxy_enabled() -> bool:
    raw = os.getenv("SERVICE_WHATSAPP_PROXY_ENABLED", "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def _forward_headers(request: Request) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in request.headers.items():
        if key.lower() in _HOP_BY_HOP:
            continue
        out[key] = value
    return out


def _response_headers(headers: Iterable[tuple[str, str]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in headers:
        lk = key.lower()
        if lk in _HOP_BY_HOP:
            continue
        out[key] = value
    return out


@router.api_route(
    "/api/v1/whatsapp/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    include_in_schema=True,
)
async def proxy_whatsapp(path: str, request: Request) -> Response:
    """Forward WhatsApp API traffic to ``SERVICE_WHATSAPP_URL``."""
    cfg = get_config()
    base = (cfg.microservice.whatsapp_url or "").strip().rstrip("/")
    if not base:
        logger.error("whatsapp.proxy.missing_target SERVICE_WHATSAPP_URL empty")
        return Response(
            content='{"detail":"WhatsApp service URL not configured"}',
            status_code=503,
            media_type="application/json",
        )

    query = str(request.url.query)
    target = f"{base}/api/v1/whatsapp/{path}"
    if query:
        target = f"{target}?{query}"

    body = await request.body()
    timeout = httpx.Timeout(max(5.0, float(cfg.microservice.api_gateway_timeout)), connect=10.0)

    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            upstream = await client.request(
                request.method,
                target,
                headers=_forward_headers(request),
                content=body if body else None,
            )
    except httpx.HTTPError as exc:
        logger.error("whatsapp.proxy.upstream_error target=%s err=%s", target, exc)
        return Response(
            content='{"detail":"WhatsApp service unavailable"}',
            status_code=502,
            media_type="application/json",
        )

    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=_response_headers(upstream.headers.items()),
        media_type=upstream.headers.get("content-type"),
    )

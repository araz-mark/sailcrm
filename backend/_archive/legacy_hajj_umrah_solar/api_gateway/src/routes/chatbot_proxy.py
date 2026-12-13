"""
Proxy public chat WebSocket traffic to the standalone chatbot microservice.

Enable with ``SERVICE_CHATBOT_PROXY_ENABLED=true`` on api-gateway when
``chatbot-service`` runs as a separate container (local docker-compose / Railway split).
"""

from __future__ import annotations

import asyncio
import os
from typing import Iterable

import httpx
import websockets
from fastapi import APIRouter, Request, Response, WebSocket, WebSocketDisconnect
from websockets.exceptions import ConnectionClosed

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


def chatbot_proxy_enabled() -> bool:
    raw = os.getenv("SERVICE_CHATBOT_PROXY_ENABLED", "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return bool(_chatbot_base_url())


def _chatbot_base_url() -> str:
    cfg = get_config()
    return (cfg.microservice.chatbot_url or "").strip().rstrip("/")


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


def _ws_target_url(base: str, path: str, query: str) -> str:
    ws_base = base.replace("http://", "ws://").replace("https://", "wss://")
    target = f"{ws_base}{path}"
    if query:
        target = f"{target}?{query}"
    return target


async def _relay_client_to_upstream(client: WebSocket, upstream: websockets.WebSocketClientProtocol) -> None:
    try:
        while True:
            message = await client.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("text") is not None:
                await upstream.send(message["text"])
            elif message.get("bytes") is not None:
                await upstream.send(message["bytes"])
    except WebSocketDisconnect:
        pass


async def _relay_upstream_to_client(
    upstream: websockets.WebSocketClientProtocol,
    client: WebSocket,
) -> None:
    try:
        async for message in upstream:
            if isinstance(message, bytes):
                await client.send_bytes(message)
            else:
                await client.send_text(message)
    except ConnectionClosed:
        pass


@router.websocket("/api/v1/chat/ws")
async def proxy_chat_websocket(websocket: WebSocket) -> None:
    """Forward chat WebSocket sessions to ``SERVICE_CHATBOT_URL``."""
    base = _chatbot_base_url()
    if not base:
        logger.error("chatbot.proxy.ws.missing_target SERVICE_CHATBOT_URL empty")
        await websocket.close(code=1011, reason="Chatbot service URL not configured")
        return

    query = str(websocket.url.query) if websocket.url.query else ""
    target = _ws_target_url(base, "/api/v1/chat/ws", query)

    try:
        upstream = await websockets.connect(target)
    except Exception as exc:
        logger.error("chatbot.proxy.ws.upstream_connect_failed target=%s err=%s", target, exc)
        await websocket.close(code=1011, reason="Chatbot service unavailable")
        return

    await websocket.accept()
    logger.info("chatbot.proxy.ws.connected target=%s", target)
    try:
        await asyncio.gather(
            _relay_client_to_upstream(websocket, upstream),
            _relay_upstream_to_client(upstream, websocket),
        )
    finally:
        await upstream.close()


@router.api_route(
    "/api/v1/chatbot/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    include_in_schema=False,
)
async def proxy_chatbot_http(path: str, request: Request) -> Response:
    """Forward chatbot HTTP API traffic to ``SERVICE_CHATBOT_URL``."""
    base = _chatbot_base_url()
    if not base:
        logger.error("chatbot.proxy.http.missing_target SERVICE_CHATBOT_URL empty")
        return Response(
            content='{"detail":"Chatbot service URL not configured"}',
            status_code=503,
            media_type="application/json",
        )

    query = str(request.url.query)
    target = f"{base}/api/v1/chatbot/{path}"
    if query:
        target = f"{target}?{query}"

    body = await request.body()
    cfg = get_config()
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
        logger.error("chatbot.proxy.http.upstream_error target=%s err=%s", target, exc)
        return Response(
            content='{"detail":"Chatbot service unavailable"}',
            status_code=502,
            media_type="application/json",
        )

    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=_response_headers(upstream.headers.items()),
        media_type=upstream.headers.get("content-type"),
    )


@router.api_route(
    "/api/v1/chat/session/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    include_in_schema=False,
)
async def proxy_chat_session_http(path: str, request: Request) -> Response:
    """Forward chat session lifecycle HTTP traffic to ``SERVICE_CHATBOT_URL``."""
    base = _chatbot_base_url()
    if not base:
        logger.error("chatbot.proxy.session.missing_target SERVICE_CHATBOT_URL empty")
        return Response(
            content='{"detail":"Chatbot service URL not configured"}',
            status_code=503,
            media_type="application/json",
        )

    query = str(request.url.query)
    target = f"{base}/api/v1/chat/session/{path}"
    if query:
        target = f"{target}?{query}"

    body = await request.body()
    cfg = get_config()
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
        logger.error("chatbot.proxy.session.upstream_error target=%s err=%s", target, exc)
        return Response(
            content='{"detail":"Chatbot service unavailable"}',
            status_code=502,
            media_type="application/json",
        )

    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=_response_headers(upstream.headers.items()),
        media_type=upstream.headers.get("content-type"),
    )

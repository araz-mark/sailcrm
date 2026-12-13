"""The staff realtime socket.

One endpoint, ``/api/v1/ws/events``, streams the events the hub receives from
Redis to the browser tab that belongs to the targeted staff member.

Three decisions worth keeping:

* **The token travels in the query string.** A browser cannot set an
  ``Authorization`` header on a WebSocket handshake, and the refresh cookie is
  scoped to ``/api/v1/auth`` so it is not sent here either. The access token is
  short-lived (minutes) and the handshake is HTTPS, which is the same trade-off
  the token has on every other request.
* **The Origin is checked against the CORS allow-list.** A socket is not covered
  by CORS, so without this any site could open one with a stolen token. A
  missing Origin (a legitimate non-browser client) is allowed; a browser always
  sends one.
* **The connection ends when the access token expires.** Nothing else would ever
  re-authorise a socket that stays open for hours, so the sender closes it with
  ``auth.expired`` and the client reconnects with a refreshed token.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from backend.libs.auth.jwt_handler import decode_token
from backend.libs.common.config import get_config
from backend.libs.common.exceptions import TokenException
from backend.libs.contracts.models.user import UserStatus
from backend.libs.db.connection import get_db_connection
from backend.libs.realtime.hub import QUEUE_MAXSIZE, get_hub
from backend.services.notifications.src.services.notification_service import (
    unread_count,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Realtime"], redirect_slashes=False)

# Application-level heartbeat: proxies (Railway's included) drop idle TCP, and
# a browser cannot see protocol-level ping frames.
HEARTBEAT_SECONDS = 25.0

# Close codes the client distinguishes. 4401 = re-authenticate and retry,
# 4403 = this origin may not connect at all.
CLOSE_UNAUTHORIZED = 4401
CLOSE_FORBIDDEN = 4403


@router.websocket("/api/v1/ws/events")
async def staff_events(
    websocket: WebSocket,
    token: str = Query(..., description="Access token (browsers cannot send headers)"),
) -> None:
    """Stream this staff member's notifications and table-refresh events."""
    principal = await _authenticate(websocket, token)
    if principal is None:
        return

    user_id = principal["user_id"]
    queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAXSIZE)
    connection_id = get_hub().register(
        user_id=user_id, role=principal["role"], queue=queue
    )

    try:
        await websocket.send_json(
            {
                "type": "ready",
                "user_id": user_id,
                "role": principal["role"],
                "heartbeat_seconds": HEARTBEAT_SECONDS,
                "unread_count": await _safe_unread(user_id),
            }
        )

        sender = asyncio.create_task(
            _pump(websocket, queue, principal.get("expires_at")), name="ws-sender"
        )
        receiver = asyncio.create_task(_drain(websocket), name="ws-receiver")

        done, pending = await asyncio.wait(
            {sender, receiver}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        for task in pending | done:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    except WebSocketDisconnect:
        logger.info("Realtime: client disconnected user=%s", user_id)
    except Exception as exc:  # noqa: BLE001 - one socket must not log a stack per tab
        logger.info("Realtime: socket error user=%s: %s", user_id, exc)
    finally:
        get_hub().unregister(connection_id)
        with contextlib.suppress(Exception):
            await websocket.close()


async def _pump(
    websocket: WebSocket,
    queue: "asyncio.Queue[Dict[str, Any]]",
    expires_at: Optional[float],
) -> None:
    """Forward queued events, keep the socket warm, and enforce token expiry."""
    while True:
        timeout = HEARTBEAT_SECONDS

        if isinstance(expires_at, (int, float)):
            remaining = float(expires_at) - time.time()
            if remaining <= 0:
                await websocket.send_json({"type": "auth.expired"})
                return
            # Wake up at expiry even when the heartbeat would fire later.
            timeout = min(timeout, remaining)

        try:
            event = await asyncio.wait_for(queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            await websocket.send_json({"type": "ping"})
            continue

        await websocket.send_json(event)


async def _drain(websocket: WebSocket) -> None:
    """Read (and ignore) client frames; their purpose is to report a close."""
    while True:
        await websocket.receive_text()


async def _authenticate(
    websocket: WebSocket, token: str
) -> Optional[Dict[str, Any]]:
    """Validate origin and token, and load the caller's account row."""
    origin = websocket.headers.get("origin")
    if origin and not _origin_allowed(origin):
        logger.warning("Realtime: refused origin %s", origin)
        await websocket.close(code=CLOSE_FORBIDDEN, reason="origin not allowed")
        return None

    try:
        payload = decode_token(token)
    except TokenException as exc:
        await websocket.close(code=CLOSE_UNAUTHORIZED, reason=str(exc))
        return None

    if payload.get("type") != "access":
        await websocket.close(
            code=CLOSE_UNAUTHORIZED, reason="an access token is required"
        )
        return None

    user_id = str(payload.get("user_id") or "").strip()
    if not user_id:
        await websocket.close(code=CLOSE_UNAUTHORIZED, reason="token has no user")
        return None

    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id, role, status FROM users WHERE id = %s", (user_id,)
                )
                row = await cur.fetchone()
    except Exception as exc:  # noqa: BLE001 - a DB blip is an auth failure here
        logger.warning("Realtime: account lookup failed for %s: %s", user_id, exc)
        await websocket.close(code=CLOSE_UNAUTHORIZED, reason="account unavailable")
        return None

    # Deactivation must close the door on an already-issued token too.
    if not row or str(row["status"]) != UserStatus.ACTIVE.value:
        await websocket.close(code=CLOSE_UNAUTHORIZED, reason="account is not active")
        return None

    await websocket.accept()
    logger.info("Realtime: user %s connected (role=%s)", user_id, row["role"])

    expires_at = payload.get("exp")
    return {
        "user_id": user_id,
        "role": str(row["role"]),
        "expires_at": float(expires_at) if isinstance(expires_at, (int, float)) else None,
    }


def _origin_allowed(origin: str) -> bool:
    """Match the handshake Origin against ``SECURITY_CORS_ORIGINS``."""
    configured = {str(item).rstrip("/") for item in get_config().security.cors_origins}
    candidate = origin.rstrip("/")
    if candidate in configured:
        return True

    # A configured entry may be a bare hostname; compare hostnames as a fallback
    # so ``https://crm.example.com`` matches ``crm.example.com``.
    host = urlparse(candidate).hostname or ""
    return bool(host) and host in {urlparse(item).hostname or item for item in configured}


async def _safe_unread(user_id: str) -> int:
    """The badge value at connect time; ``0`` when the read fails."""
    try:
        return await unread_count(user_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Realtime: unread count failed for %s: %s", user_id, exc)
        return 0

"""
Tenant-scoped WebSocket: subscribes to Redis pub/sub for ecommerce realtime events.
"""

import asyncio
import logging
from typing import Any, Optional

import redis.asyncio as redis
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from websockets.exceptions import ConnectionClosed

from backend.libs.auth.jwt_handler import get_current_user_token
from backend.libs.common.config import get_config
from backend.libs.common.exceptions import TokenException
from backend.libs.events.tenant_events import tenant_events_channel

_WS_DISCONNECT = (WebSocketDisconnect, ConnectionClosed)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Realtime"])


def _redis_client() -> redis.Redis:
    cfg = get_config()
    kwargs = {"encoding": "utf-8", "decode_responses": True}
    if cfg.redis.ssl:
        kwargs["ssl_cert_reqs"] = cfg.redis.ssl_cert_reqs
    return redis.from_url(cfg.redis.redis_url, **kwargs)


@router.websocket("/api/v1/ws/events")
async def tenant_events_websocket(
    websocket: WebSocket,
    access_token: str = Query(..., description="JWT access token (browser WS cannot send Authorization header)"),
):
    """
    Stream JSON events for the authenticated tenant (orders, future catalog signals).

    Messages are published to Redis after webhook workers commit durable state.
    """
    try:
        user = get_current_user_token(access_token)
    except TokenException as exc:
        await websocket.close(code=4401, reason=str(exc))
        return

    tenant_id = user.get("tenant_id")
    if not tenant_id:
        await websocket.close(code=4401, reason="tenant missing")
        return

    await websocket.accept()
    channel = tenant_events_channel(str(tenant_id))
    client: Optional[redis.Redis] = None
    pubsub: Any = None
    drain_task: Optional[asyncio.Task[None]] = None

    async def _wait_client_disconnect() -> None:
        """Exit when the browser drops the socket (refresh, navigation, HMR)."""
        try:
            while True:
                incoming = await websocket.receive()
                if incoming.get("type") == "websocket.disconnect":
                    return
        except _WS_DISCONNECT:
            return
        except Exception:
            return

    try:
        client = _redis_client()
        pubsub = client.pubsub()
        await pubsub.subscribe(channel)
        logger.info("ws events subscribed tenant_id=%s channel=%s", tenant_id, channel)
        drain_task = asyncio.create_task(_wait_client_disconnect())

        while True:
            if drain_task.done():
                break
            try:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("pubsub get_message error: %s", exc)
                await asyncio.sleep(1.0)
                continue

            if msg is None:
                continue

            if msg.get("type") != "message":
                continue

            data = msg.get("data")
            if not isinstance(data, str):
                continue
            try:
                await websocket.send_text(data)
            except _WS_DISCONNECT:
                logger.info("ws events client disconnected tenant_id=%s", tenant_id)
                break
            except RuntimeError:
                # ASGI send after the socket is already closing.
                break
    except _WS_DISCONNECT:
        logger.info("ws events connection closed tenant_id=%s", tenant_id)
    finally:
        if drain_task is not None:
            drain_task.cancel()
            try:
                await drain_task
            except (asyncio.CancelledError, Exception):
                pass
        if pubsub is not None:
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.close()
            except Exception:
                pass
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass

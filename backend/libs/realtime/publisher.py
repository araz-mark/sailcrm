"""Publish one realtime event; never fail the write that produced it.

The publisher keeps a single Redis client for the life of the process instead
of the create-connect-publish-close pattern elsewhere in ``libs/events``: a TLS
handshake to Upstash on every lead would add seconds to intake, and a burst of
enquiries would open as many sockets as there are events.

Publishing is best effort by design. The notification row is already committed
before this runs, so a Redis outage costs the *pop-up*, not the notification —
the browser's next bell read (the poll fallback) still finds it.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

import redis.asyncio as redis

from backend.libs.common.config import get_config
from backend.libs.realtime.events import STAFF_EVENTS_CHANNEL

logger = logging.getLogger(__name__)

_client: Optional[redis.Redis] = None


def _connection_kwargs() -> Dict[str, Any]:
    cfg = get_config()
    kwargs: Dict[str, Any] = {"encoding": "utf-8", "decode_responses": True}
    if cfg.redis.ssl:
        kwargs["ssl_cert_reqs"] = cfg.redis.ssl_cert_reqs
    return kwargs


async def _get_client() -> redis.Redis:
    global _client
    if _client is not None:
        return _client

    cfg = get_config()
    _client = redis.from_url(
        cfg.redis.redis_url,
        socket_connect_timeout=cfg.redis.socket_connect_timeout,
        socket_timeout=cfg.redis.socket_timeout,
        max_connections=cfg.redis.max_connections,
        **_connection_kwargs(),
    )
    return _client


async def publish_staff_event(event: Dict[str, Any]) -> bool:
    """Publish ``event`` to the staff channel. ``False`` means "not delivered"."""
    global _client

    try:
        client = await _get_client()
        await client.publish(
            STAFF_EVENTS_CHANNEL,
            json.dumps(event, default=str, separators=(",", ":")),
        )
        return True
    except Exception as exc:  # noqa: BLE001 - a missed pop-up must not fail intake
        logger.warning(
            "Realtime publish failed for %s (the notification row is already stored): %s",
            event.get("type"),
            exc,
        )
        # Drop the client so the next event reconnects rather than reusing a
        # socket Redis has already closed (Upstash closes idle TLS links).
        _client = None
        return False


async def close_publisher() -> None:
    """Release the publishing connection on shutdown."""
    global _client
    client, _client = _client, None
    if client is None:
        return
    try:
        await client.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Realtime publisher close failed: %s", exc)

"""The one Redis subscriber per API process.

Every worker runs exactly one of these, so a user's socket is delivered by the
process that owns it no matter which worker accepted the write. Subscribing once
per process (rather than once per socket) is also what keeps the Upstash
connection count flat as staff open more tabs.

Failure is expected and handled: Upstash drops idle TLS connections and a
deploy can start while Redis is briefly unreachable, so the loop reconnects with
an exponential backoff and never lets an exception escape into the event loop.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional

import redis.asyncio as redis

from backend.libs.common.config import get_config
from backend.libs.realtime.events import STAFF_EVENTS_CHANNEL
from backend.libs.realtime.hub import get_hub

logger = logging.getLogger(__name__)

_INITIAL_BACKOFF_SECONDS = 2.0
_MAX_BACKOFF_SECONDS = 30.0

_task: Optional[asyncio.Task] = None


def _connection_kwargs() -> Dict[str, Any]:
    cfg = get_config()
    kwargs: Dict[str, Any] = {"encoding": "utf-8", "decode_responses": True}
    if cfg.redis.ssl:
        kwargs["ssl_cert_reqs"] = cfg.redis.ssl_cert_reqs
    return kwargs


async def _listen_forever() -> None:
    cfg = get_config()
    backoff = _INITIAL_BACKOFF_SECONDS

    while True:
        client: Optional[redis.Redis] = None
        try:
            client = redis.from_url(
                cfg.redis.redis_url,
                socket_connect_timeout=cfg.redis.socket_connect_timeout,
                socket_timeout=None,
                **_connection_kwargs(),
            )
            async with client.pubsub() as pubsub:
                await pubsub.subscribe(STAFF_EVENTS_CHANNEL)
                logger.info(
                    "Realtime: subscribed to %s (open connections=%s)",
                    STAFF_EVENTS_CHANNEL,
                    get_hub().connection_count,
                )
                backoff = _INITIAL_BACKOFF_SECONDS

                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    raw = message.get("data")
                    if not isinstance(raw, str):
                        continue
                    try:
                        event = json.loads(raw)
                    except ValueError:
                        logger.warning("Realtime: ignored malformed event %r", raw[:120])
                        continue
                    get_hub().deliver(event)
        except asyncio.CancelledError:
            logger.info("Realtime: subscriber stopped")
            raise
        except Exception as exc:  # noqa: BLE001 - reconnect instead of crashing
            logger.warning(
                "Realtime: subscriber error (%s); retrying in %.0fs", exc, backoff
            )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, _MAX_BACKOFF_SECONDS)
        finally:
            if client is not None:
                try:
                    await client.close()
                except Exception:  # noqa: BLE001
                    pass


async def start_subscriber() -> None:
    """Start the background subscriber (idempotent)."""
    global _task
    if _task is not None and not _task.done():
        return
    _task = asyncio.create_task(_listen_forever(), name="realtime-subscriber")


async def stop_subscriber() -> None:
    """Cancel the background subscriber on shutdown."""
    global _task
    task, _task = _task, None
    if task is None:
        return
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):  # noqa: BLE001
        pass

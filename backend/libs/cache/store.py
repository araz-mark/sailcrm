"""JSON cache in Redis, used by the staff dashboard reads.

Every helper degrades instead of failing: a cache that is down must slow a page
down, never break it. A connection error disables the cache for
``_RETRY_AFTER_SECONDS`` so a dead Redis costs one attempt per window rather
than one per request, and every caller treats ``None`` as "read the database".

Two shapes of key live here:

* ``...:<name>`` — a value with a TTL (``set_json`` / ``get_json``).
* ``...:<name>:rev`` — a counter bumped by writes (``increment``). Cached reads
  embed the counter in their key, so an invalidation costs one ``INCR`` on the
  write path and no key enumeration on the read path. The dashboard is a
  read-heavy surface on a free-tier database, and ``SCAN`` over a shared
  keyspace is exactly the command budget worth not spending.

Redis is configured by ``REDIS_URL`` (``rediss://`` for Upstash's TLS endpoint);
see ``backend/libs/common/config.py``. Rate-limit and lockout counters live in
``backend/libs/security`` and deliberately do not share this namespace.
"""

from __future__ import annotations

import json
import time
from typing import Any, Optional

import redis.asyncio as redis_async

from backend.libs.common.config import get_config
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

# Everything this module writes sits under one prefix, so a cache wipe is a
# single ``SCAN sial:cache:v1:*`` and can never touch a rate-limit counter.
KEY_PREFIX = "sial:cache:v1"

# Back-off after a failed connection attempt.
_RETRY_AFTER_SECONDS = 30

_client: Optional[redis_async.Redis] = None
_disabled_until = 0.0


def key(*parts: object) -> str:
    """Build a namespaced cache key, e.g. ``key("leads", 30)``."""
    return ":".join([KEY_PREFIX, *[str(part) for part in parts]])


def _connection_kwargs() -> dict:
    cfg = get_config()
    kwargs: dict = {"encoding": "utf-8", "decode_responses": True}
    # ``rediss://`` already negotiates TLS; the cert argument only has an effect
    # when libssl would otherwise verify Upstash's chain.
    if cfg.redis.ssl:
        kwargs["ssl_cert_reqs"] = cfg.redis.ssl_cert_reqs
    return kwargs


async def get_client() -> Optional[redis_async.Redis]:
    """Return a live client, or ``None`` when caching is unusable."""
    global _client, _disabled_until

    if time.monotonic() < _disabled_until:
        return None
    if _client is not None:
        return _client

    cfg = get_config()
    try:
        client = redis_async.from_url(
            cfg.redis.redis_url,
            socket_connect_timeout=cfg.redis.socket_connect_timeout,
            socket_timeout=cfg.redis.socket_timeout,
            max_connections=cfg.redis.max_connections,
            **_connection_kwargs(),
        )
        await client.ping()
    except Exception as exc:  # noqa: BLE001 - degradation is the design
        _disabled_until = time.monotonic() + _RETRY_AFTER_SECONDS
        logger.warning(
            "Cache unavailable for %ss (dashboard reads hit the database): %s",
            _RETRY_AFTER_SECONDS,
            exc,
        )
        return None

    _client = client
    logger.info("Cache: Redis connection established")
    return _client


async def get_json(name: str) -> Optional[Any]:
    """Read a JSON value, or ``None`` when missing/unreadable."""
    client = await get_client()
    if client is None:
        return None
    try:
        raw = await client.get(name)
    except Exception as exc:  # noqa: BLE001 - a cache miss is a valid answer
        logger.warning("Cache read failed for %s: %s", name, exc)
        return None
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("Cache entry %s is not JSON; ignoring it", name)
        return None


async def set_json(name: str, value: Any, ttl_seconds: int) -> bool:
    """Store a JSON value with a TTL. ``False`` means the cache skipped it."""
    client = await get_client()
    if client is None:
        return False
    try:
        payload = json.dumps(value, default=str, separators=(",", ":"))
        await client.set(name, payload, ex=max(1, int(ttl_seconds)))
        return True
    except Exception as exc:  # noqa: BLE001 - writing the cache is best effort
        logger.warning("Cache write failed for %s: %s", name, exc)
        return False


async def get_int(name: str) -> Optional[int]:
    """Read a counter, or ``None`` when missing/unreadable."""
    client = await get_client()
    if client is None:
        return None
    try:
        raw = await client.get(name)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Cache read failed for %s: %s", name, exc)
        return None
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


async def increment(name: str) -> Optional[int]:
    """Bump a counter and return the new value.

    Callers use the result only as a cache-key component, so a failed bump
    (``None``) must be treated as "cache unavailable" rather than "revision 0":
    serving the previous revision is correct, serving revision 0 is not.
    """
    client = await get_client()
    if client is None:
        return None
    try:
        return int(await client.incr(name))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Cache increment failed for %s: %s", name, exc)
        return None


async def delete(name: str) -> None:
    """Drop one key. Used when a caller knows the exact key."""
    client = await get_client()
    if client is None:
        return
    try:
        await client.delete(name)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Cache delete failed for %s: %s", name, exc)


async def close() -> None:
    """Release the connection on shutdown."""
    global _client
    client, _client = _client, None
    if client is None:
        return
    try:
        await client.close()
        logger.info("Cache: Redis connection closed")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Cache close failed: %s", exc)

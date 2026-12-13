"""Redis pub/sub for per-tenant realtime events (orders, catalog, etc.)."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

import redis.asyncio as redis

from backend.libs.common.config import get_config

logger = logging.getLogger(__name__)

_client: Optional[redis.Redis] = None


def _redis_kwargs() -> Dict[str, Any]:
    cfg = get_config()
    kwargs: Dict[str, Any] = {"encoding": "utf-8", "decode_responses": True}
    if cfg.redis.ssl:
        kwargs["ssl_cert_reqs"] = cfg.redis.ssl_cert_reqs
    return kwargs


def _get_redis() -> redis.Redis:
    global _client
    if _client is None:
        cfg = get_config()
        _client = redis.from_url(cfg.redis.redis_url, **_redis_kwargs())
    return _client


_TENANT_EVENTS_CHANNEL_PREFIX = "ec:tenant:"
_TENANT_EVENTS_CHANNEL_SUFFIX = ":events"


def tenant_events_channel(tenant_id: str) -> str:
    """Redis channel name for per-tenant realtime notifications."""
    return f"{_TENANT_EVENTS_CHANNEL_PREFIX}{tenant_id}{_TENANT_EVENTS_CHANNEL_SUFFIX}"


def parse_tenant_id_from_channel(channel: str) -> Optional[str]:
    """Extract tenant_id from ``ec:tenant:{tenant_id}:events``."""
    if not channel.startswith(_TENANT_EVENTS_CHANNEL_PREFIX):
        return None
    if not channel.endswith(_TENANT_EVENTS_CHANNEL_SUFFIX):
        return None
    return channel[len(_TENANT_EVENTS_CHANNEL_PREFIX) : -len(_TENANT_EVENTS_CHANNEL_SUFFIX)]


async def publish_tenant_event(tenant_id: str, message: Dict[str, Any]) -> None:
    """
    Publish a JSON-serialized event to every subscriber for the tenant.

    Used after durable work (e.g. order upsert) so API gateway WebSockets can fan out.
    """
    try:
        r = _get_redis()
        await r.publish(tenant_events_channel(tenant_id), json.dumps(message))
    except Exception as exc:
        logger.warning("publish_tenant_event failed tenant=%s: %s", tenant_id, exc, exc_info=True)

"""Shared revision counter for the CRM list caches (leads and bookings).

Both staff list endpoints cache whole pages in Redis under keys that embed a
revision counter (see ``backend/libs/cache/store`` for why revision keys beat
``SCAN``). Any write that can change what a list shows bumps the counter with
one ``INCR``, so every cached page — for every filter and search term — is
replaced by the next read instead of waiting for its TTL.
"""

from __future__ import annotations

from typing import Optional

from backend.libs.cache import store as cache
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

_REVISION_KEY = "crm:lists:rev"


async def current_revision() -> Optional[int]:
    """Revision to embed in a list cache key, or ``None`` when Redis is down.

    A missing counter is revision 0 (the first deploy before any write), so
    only an unreachable client disables caching.
    """
    if await cache.get_client() is None:
        return None
    return await cache.get_int(cache.key(_REVISION_KEY)) or 0


def list_cache_key(namespace: str, revision: int, *parts: object) -> str:
    """Build a list cache key scoped to this revision and these query params."""
    return cache.key(namespace, revision, *parts)


async def invalidate_crm_lists() -> None:
    """Make every cached leads/bookings page rebuild on its next read.

    Called after a write commits. Failures are logged and ignored: a stale list
    for one TTL is acceptable, a failed write is not.
    """
    revision = await cache.increment(cache.key(_REVISION_KEY))
    if revision is None:
        logger.warning("CRM list cache not invalidated (cache unavailable)")
        return
    logger.info("CRM list cache invalidated (revision %s)", revision)


__all__ = ["current_revision", "invalidate_crm_lists", "list_cache_key"]

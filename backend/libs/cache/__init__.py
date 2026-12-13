"""Redis client access. Pub/sub lives in ``backend.libs.events``.

``store`` is the supported cache: it reads ``REDIS_URL`` straight from the app
config and degrades to "no cache" when Redis is unreachable. ``RedisClient`` is
the older singleton wrapper, kept for callers that want the raw redis client.

The legacy lead cache (``lead_cache.py`` / ``lead_cache_keys.py``) moved to
``backend/_archive/legacy_hajj_umrah_solar/libs/cache/``.
"""

from backend.libs.cache import store
from backend.libs.cache.redis_client import RedisClient

__all__ = [
    "RedisClient",
    "store",
]

from __future__ import annotations

import logging
from typing import Any, Optional, Sequence

import redis.asyncio as redis

from backend.libs.common.config import get_config

logger = logging.getLogger(__name__)


def _redis_settings() -> dict:
    """The app's Redis settings, shaped as the ``redis`` config mapping.

    ``config.redis`` is a settings object, not a dict: reading it through
    ``get_config()`` is what keeps ``REDIS_URL`` (Upstash's ``rediss://``
    endpoint) authoritative here instead of a non-existent service config.
    """
    redis_config = get_config().redis
    return {
        "url": redis_config.redis_url,
        "host": redis_config.host,
        "port": redis_config.port,
        "password": redis_config.password,
        "db": redis_config.db,
        "ssl": redis_config.ssl,
        "ssl_cert_reqs": redis_config.ssl_cert_reqs,
        "socket_timeout": redis_config.socket_timeout,
        "socket_connect_timeout": redis_config.socket_connect_timeout,
        "max_connections": redis_config.max_connections,
    }


class RedisClient:
    _instance: Optional["RedisClient"] = None
    _client: Optional[redis.Redis] = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super(RedisClient, cls).__new__(cls)
        return cls._instance

    def __init__(self, service_name: str = "core"):
        """Initialize Redis connection if not already initialized."""
        if self._client is None:
            config = _redis_settings()
            redis_config = config

            if not redis_config:
                logger.warning("Redis configuration not found. Caching will be disabled.")
                return

            try:
                common_kwargs: dict[str, Any] = {
                    "decode_responses": True,
                    "socket_timeout": redis_config.get("socket_timeout", 5),
                    "socket_connect_timeout": redis_config.get("socket_connect_timeout", 5),
                    "max_connections": redis_config.get("max_connections", 10),
                }
                explicit_url = redis_config.get("url")
                if explicit_url:
                    if redis_config.get("ssl", False):
                        common_kwargs["ssl_cert_reqs"] = redis_config.get(
                            "ssl_cert_reqs",
                            "none",
                        )
                    self._client = redis.from_url(str(explicit_url), **common_kwargs)
                else:
                    self._client = redis.Redis(
                        host=redis_config.get("host", "localhost"),
                        port=redis_config.get("port", 6379),
                        password=redis_config.get("password"),
                        db=redis_config.get("db", 0),
                        ssl=redis_config.get("ssl", False),
                        ssl_cert_reqs=redis_config.get("ssl_cert_reqs", "none"),
                        **common_kwargs,
                    )
                logger.info(f"Redis Client initialized for service: {service_name}")
            except Exception as e:
                logger.error(f"Failed to initialize Redis Client: {e}")
                self._client = None

    async def get_client(self) -> Optional[redis.Redis]:
        """Get the underlying redis-py client."""
        if self._client:
            try:
                await self._client.ping()
                return self._client
            except Exception as e:
                 logger.error(f"Redis ping failed, connection might be lost: {e}")
                 # Ensure we don't return a broken client if possible, or let the caller handle retry
                 return self._client
        return None

    async def close(self):
        """Close the Redis connection."""
        if self._client:
            await self._client.close()
            logger.info("Redis connection closed.")
            
    # --- Helper wrappers (optional) ---
    async def get(self, key: str) -> Optional[str]:
        if not self._client: return None
        try:
            return await self._client.get(key)
        except Exception as e:
            logger.error(f"Redis GET failed for key {key}: {e}")
            return None

    async def set(self, key: str, value: Any, ex: int = None):
        if not self._client: return
        try:
            await self._client.set(key, value, ex=ex)
        except Exception as e:
            logger.error(f"Redis SET failed for key {key}: {e}")
            
    async def delete(self, key: str):
        if not self._client:
            return
        try:
            await self._client.delete(key)
        except Exception as e:
            logger.error(f"Redis DELETE failed for key {key}: {e}")

    async def delete_many(self, keys: Sequence[str]) -> None:
        if not self._client or not keys:
            return
        try:
            await self._client.delete(*keys)
        except Exception as e:
            logger.error("Redis DELETE many failed: %s", e)

    async def mget(self, keys: Sequence[str]) -> list[Optional[str]]:
        if not self._client or not keys:
            return [None] * len(keys)
        try:
            return list(await self._client.mget(list(keys)))
        except Exception as e:
            logger.error("Redis MGET failed: %s", e)
            return [None] * len(keys)

    async def sadd(self, key: str, *members: str) -> None:
        if not self._client or not members:
            return
        try:
            await self._client.sadd(key, *members)
        except Exception as e:
            logger.error("Redis SADD failed for key %s: %s", key, e)

    async def srem(self, key: str, *members: str) -> None:
        if not self._client or not members:
            return
        try:
            await self._client.srem(key, *members)
        except Exception as e:
            logger.error("Redis SREM failed for key %s: %s", key, e)

    async def smembers(self, key: str) -> set[str]:
        if not self._client:
            return set()
        try:
            members = await self._client.smembers(key)
            return set(members or [])
        except Exception as e:
            logger.error("Redis SMEMBERS failed for key %s: %s", key, e)
            return set()

    async def expire(self, key: str, seconds: int) -> None:
        if not self._client:
            return
        try:
            await self._client.expire(key, seconds)
        except Exception as e:
            logger.error("Redis EXPIRE failed for key %s: %s", key, e)

"""
Rate limiting middleware for FastAPI.
Protects against brute force attacks and API abuse.

Production / multi-instance: uses Redis sorted-set sliding window so limits are
shared across all replicas. Falls back to per-process memory when Redis is
disabled or unreachable (with a warning).
"""

from __future__ import annotations

import hashlib
import math
import secrets
import time
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

import redis.asyncio as redis_async
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import ErrorCode
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

# Atomic sliding-window check + optional insert (matches legacy per-process semantics).
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local expire_pad = tonumber(ARGV[5])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local oldest_ts = tonumber(oldest[2])
  return {0, count, oldest_ts}
end
redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, window + expire_pad)
local oldest_ok = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
local oldest_ts_ok = tonumber(oldest_ok[2])
return {1, count + 1, oldest_ts_ok}
"""

_redis_rl_client: Optional[redis_async.Redis] = None
_last_redis_unavailable_log: float = 0.0


async def _get_redis_rate_limit_client() -> Optional[redis_async.Redis]:
    """Lazy singleton async Redis client for rate limiting (retries if Redis was down)."""
    global _redis_rl_client, _last_redis_unavailable_log
    cfg = get_config()
    if not cfg.security.rate_limit_use_redis:
        return None

    if _redis_rl_client is not None:
        try:
            await _redis_rl_client.ping()
            return _redis_rl_client
        except Exception:
            _redis_rl_client = None

    try:
        kwargs: Dict[str, object] = {"encoding": "utf-8", "decode_responses": False}
        if cfg.redis.ssl:
            kwargs["ssl_cert_reqs"] = cfg.redis.ssl_cert_reqs
        client = redis_async.from_url(
            cfg.redis.redis_url,
            socket_connect_timeout=cfg.redis.socket_connect_timeout,
            socket_timeout=cfg.redis.socket_timeout,
            **kwargs,
        )
        await client.ping()
        _redis_rl_client = client
        logger.info("Rate limit: using Redis backend (%s)", cfg.security.rate_limit_redis_key_prefix)
        return _redis_rl_client
    except Exception as exc:
        now = time.time()
        if now - _last_redis_unavailable_log > 60.0:
            logger.warning(
                "Rate limit: Redis unavailable (%s); using in-memory fallback until Redis is reachable",
                exc,
            )
            _last_redis_unavailable_log = now
        return None


def _path_key_segment(path: str) -> str:
    """Stable short segment for Redis keys (avoid raw path characters)."""
    return hashlib.sha256(path.encode("utf-8")).hexdigest()[:20]


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Rate limiting middleware.

    Uses Redis when ``SECURITY_RATE_LIMIT_USE_REDIS`` is true (default) so limits
    apply across Cloud Run / K8s replicas. Uses in-memory storage as fallback.
    """

    def __init__(
        self,
        app: ASGIApp,
        requests_per_minute: Optional[int] = None,
        window_seconds: Optional[int] = None,
        strict_paths: Optional[Dict[str, Tuple[int, int]]] = None,
    ):
        super().__init__(app)
        config = get_config()

        self.requests_per_minute = requests_per_minute or config.security.rate_limit_requests
        self.window_seconds = window_seconds or config.security.rate_limit_window

        if config.is_development():
            login_limit = config.security.auth_login_limit * 3
            refresh_limit = config.security.auth_refresh_limit * 2
        else:
            login_limit = config.security.auth_login_limit
            refresh_limit = config.security.auth_refresh_limit

        self.strict_paths = strict_paths or {
            "/api/v1/auth/login": (login_limit, 60),
            "/api/v1/auth/refresh": (refresh_limit, 60),
        }

        self._key_prefix = config.security.rate_limit_redis_key_prefix

        self.request_history: Dict[str, List[datetime]] = defaultdict(list)
        self._last_cleanup = datetime.utcnow()
        self._cleanup_interval = timedelta(minutes=5)

    def _limits_for_path(self, path: str) -> Tuple[int, int]:
        if path in self.strict_paths:
            return self.strict_paths[path]
        return self.requests_per_minute, self.window_seconds

    def _get_client_identifier(self, request: Request) -> str:
        user_id = getattr(request.state, "user_id", None)
        if user_id:
            return f"user:{user_id}"

        client_ip = request.client.host if request.client else "unknown"
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for:
            client_ip = forwarded_for.split(",")[0].strip()

        return f"ip:{client_ip}"

    def _cleanup_old_entries(self) -> None:
        now = datetime.utcnow()
        if now - self._last_cleanup < self._cleanup_interval:
            return

        cutoff_time = now - timedelta(seconds=self.window_seconds * 2)

        for identifier in list(self.request_history.keys()):
            self.request_history[identifier] = [
                ts for ts in self.request_history[identifier] if ts > cutoff_time
            ]
            if not self.request_history[identifier]:
                del self.request_history[identifier]

        self._last_cleanup = now

    def _check_rate_limit_memory(
        self,
        identifier: str,
        path: str,
        now: datetime,
    ) -> Tuple[bool, int, int, int]:
        self._cleanup_old_entries()

        max_requests, window = self._limits_for_path(path)
        # History is per (client, path), mirroring the Redis key. Keying only by
        # client made every earlier call from the IP count against a strict
        # path's budget: a wizard's availability GETs and draft POSTs ate the
        # 5/min confirm allowance before the visitor even pressed Book.
        history = self.request_history[f"{identifier}:{path}"]

        cutoff_time = now - timedelta(seconds=window)
        history[:] = [ts for ts in history if ts > cutoff_time]

        request_count = len(history)
        is_allowed = request_count < max_requests
        remaining = max(0, max_requests - request_count)

        if history:
            oldest_request = min(history)
            reset_time = oldest_request + timedelta(seconds=window)
            reset_seconds = max(0, int((reset_time - now).total_seconds()))
        else:
            reset_seconds = window

        if is_allowed:
            history.append(now)

        return is_allowed, remaining, reset_seconds, max_requests

    async def _check_rate_limit_redis(
        self,
        client: redis_async.Redis,
        identifier: str,
        path: str,
        now_mono: float,
    ) -> Tuple[bool, int, int, int]:
        max_requests, window = self._limits_for_path(path)
        path_seg = _path_key_segment(path)
        safe_id = identifier.replace(" ", "_")[:200]
        redis_key = f"{self._key_prefix}:{path_seg}:{safe_id}"
        member = f"{now_mono:.6f}:{secrets.token_hex(8)}"
        expire_pad = max(5, min(60, window // 10 + 1))

        raw = await client.eval(
            _SLIDING_WINDOW_LUA,
            1,
            redis_key,
            str(now_mono),
            str(window),
            str(max_requests),
            member,
            str(window + expire_pad),
        )

        allowed_flag = int(raw[0])
        count_after = int(raw[1])
        third = raw[2]
        oldest_ts = float(third) if third is not None else now_mono

        if allowed_flag == 1:
            remaining = max(0, max_requests - count_after)
            reset_seconds = max(
                1,
                int(math.ceil(oldest_ts + window - now_mono)),
            )
            return True, remaining, reset_seconds, max_requests

        remaining = 0
        reset_seconds = max(1, int(math.ceil(oldest_ts + window - now_mono)))
        return False, remaining, reset_seconds, max_requests

    async def dispatch(self, request: Request, call_next):
        if request.method == "OPTIONS":
            return await call_next(request)
        if request.url.path in ["/health", "/docs", "/redoc", "/openapi.json"]:
            return await call_next(request)

        identifier = self._get_client_identifier(request)
        path = request.url.path
        now_dt = datetime.utcnow()
        max_for_path = self._limits_for_path(path)[0]

        redis_client: Optional[redis_async.Redis] = None
        cfg = get_config()
        if cfg.security.rate_limit_use_redis:
            redis_client = await _get_redis_rate_limit_client()

        if redis_client is not None:
            try:
                now_mono = time.time()
                is_allowed, remaining, reset_seconds, limit_hdr = await self._check_rate_limit_redis(
                    redis_client,
                    identifier,
                    path,
                    now_mono,
                )
            except Exception as exc:
                logger.warning(
                    "Rate limit Redis eval failed, using memory fallback: %s",
                    exc,
                    extra={"path": path},
                )
                is_allowed, remaining, reset_seconds, limit_hdr = self._check_rate_limit_memory(
                    identifier, path, now_dt
                )
        else:
            is_allowed, remaining, reset_seconds, limit_hdr = self._check_rate_limit_memory(
                identifier, path, now_dt
            )

        if not is_allowed:
            logger.warning(
                "Rate limit exceeded for %s on %s",
                identifier,
                path,
                extra={
                    "identifier": identifier,
                    "path": path,
                    "remaining": remaining,
                    "reset_seconds": reset_seconds,
                },
            )

            return JSONResponse(
                status_code=429,
                content={
                    "error": "Rate limit exceeded",
                    "error_code": ErrorCode.RATE_LIMIT_EXCEEDED.value,
                    "message": "Too many requests. Please try again later.",
                    "retry_after": reset_seconds,
                    "details": {
                        "remaining": remaining,
                        "reset_seconds": reset_seconds,
                    },
                },
                headers={
                    "X-RateLimit-Limit": str(limit_hdr),
                    "X-RateLimit-Remaining": str(remaining),
                    "X-RateLimit-Reset": str(reset_seconds),
                    "Retry-After": str(reset_seconds),
                },
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit_hdr)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-RateLimit-Reset"] = str(reset_seconds)
        return response

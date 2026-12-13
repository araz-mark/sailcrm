"""
Account lockout mechanism for authentication.
Prevents brute force attacks by locking accounts after failed login attempts.

Production / multi-instance: uses Redis for counters and lock expiry so lockout
applies across all replicas. Falls back to per-process memory when Redis is
disabled or unreachable (with throttled warnings).
"""

from __future__ import annotations

import hashlib
import secrets
import time
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

import redis.asyncio as redis_async

from backend.libs.common.config import get_config
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

_RECORD_FAIL_LUA = """
local fail_key = KEYS[1]
local lock_key = KEYS[2]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local max_fail = tonumber(ARGV[3])
local lock_until = tonumber(ARGV[4])
local lock_ttl = tonumber(ARGV[5])
local member = ARGV[6]
local expire_pad = tonumber(ARGV[7])

redis.call('ZREMRANGEBYSCORE', fail_key, '-inf', now - window)
redis.call('ZADD', fail_key, now, member)
redis.call('EXPIRE', fail_key, window + expire_pad)
local cnt = redis.call('ZCARD', fail_key)
if cnt >= max_fail then
  redis.call('SET', lock_key, tostring(lock_until), 'EX', lock_ttl)
  return {1, cnt}
end
return {0, cnt}
"""

_redis_lockout_client: Optional[redis_async.Redis] = None
_last_redis_lockout_log: float = 0.0


async def _get_redis_lockout_client() -> Optional[redis_async.Redis]:
    """Lazy singleton async Redis client for account lockout."""
    global _redis_lockout_client, _last_redis_lockout_log
    cfg = get_config()
    if not cfg.security.account_lockout_use_redis:
        return None

    if _redis_lockout_client is not None:
        try:
            await _redis_lockout_client.ping()
            return _redis_lockout_client
        except Exception:
            _redis_lockout_client = None

    try:
        kwargs: Dict[str, object] = {"encoding": "utf-8", "decode_responses": True}
        if cfg.redis.ssl:
            kwargs["ssl_cert_reqs"] = cfg.redis.ssl_cert_reqs
        client = redis_async.from_url(
            cfg.redis.redis_url,
            socket_connect_timeout=cfg.redis.socket_connect_timeout,
            socket_timeout=cfg.redis.socket_timeout,
            **kwargs,
        )
        await client.ping()
        _redis_lockout_client = client
        logger.info(
            "Account lockout: using Redis backend (%s)",
            cfg.security.account_lockout_redis_key_prefix,
        )
        return _redis_lockout_client
    except Exception as exc:
        now = time.time()
        if now - _last_redis_lockout_log > 60.0:
            logger.warning(
                "Account lockout: Redis unavailable (%s); using in-memory fallback until Redis is reachable",
                exc,
            )
            _last_redis_lockout_log = now
        return None


def _redis_suffix(identifier: str) -> str:
    return hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:32]


class AccountLockoutManager:
    """
    Manages account lockout after failed login attempts.

    Uses Redis when ``SECURITY_ACCOUNT_LOCKOUT_USE_REDIS`` is true (default).
    """

    def __init__(
        self,
        max_failed_attempts: int = 5,
        lockout_duration_minutes: int = 15,
        reset_window_minutes: int = 15,
    ):
        self.max_failed_attempts = max_failed_attempts
        self.lockout_duration = timedelta(minutes=lockout_duration_minutes)
        self.reset_window = timedelta(minutes=reset_window_minutes)

        cfg = get_config()
        self._use_redis = cfg.security.account_lockout_use_redis
        self._key_prefix = cfg.security.account_lockout_redis_key_prefix

        self.attempt_history: Dict[str, List[Tuple[datetime, bool]]] = defaultdict(list)
        self.locked_accounts: Dict[str, datetime] = {}

    def _get_identifier(self, email: str) -> str:
        return email.strip().lower()

    def _fail_lock_keys(self, identifier: str) -> Tuple[str, str]:
        suffix = _redis_suffix(identifier)
        return (
            f"{self._key_prefix}:fail:{suffix}",
            f"{self._key_prefix}:lock:{suffix}",
        )

    def _cleanup_old_entries(self, identifier: str) -> None:
        now = datetime.utcnow()
        cutoff_time = now - self.reset_window

        self.attempt_history[identifier] = [
            (ts, success)
            for ts, success in self.attempt_history[identifier]
            if ts > cutoff_time
        ]

    def _check_lockout_memory(self, email: str) -> Tuple[bool, Optional[datetime]]:
        identifier = self._get_identifier(email)

        if identifier in self.locked_accounts:
            lockout_until = self.locked_accounts[identifier]
            now = datetime.utcnow()

            if now < lockout_until:
                remaining_minutes = int((lockout_until - now).total_seconds() / 60)
                logger.warning(
                    "Account locked: %s - unlocks in %s minutes",
                    email,
                    remaining_minutes,
                )
                return True, lockout_until

            del self.locked_accounts[identifier]

        return False, None

    async def _check_lockout_redis(
        self,
        client: redis_async.Redis,
        email: str,
    ) -> Tuple[bool, Optional[datetime]]:
        _, lock_key = self._fail_lock_keys(self._get_identifier(email))
        raw = await client.get(lock_key)
        if raw is None:
            return False, None

        try:
            expiry_ts = float(raw)
        except (TypeError, ValueError):
            await client.delete(lock_key)
            return False, None

        now_ts = time.time()
        if now_ts >= expiry_ts:
            await client.delete(lock_key)
            return False, None

        lockout_until = datetime.utcfromtimestamp(expiry_ts)
        remaining_minutes = int((expiry_ts - now_ts) / 60)
        logger.warning(
            "Account locked: %s - unlocks in %s minutes",
            email,
            remaining_minutes,
        )
        return True, lockout_until

    async def check_lockout(self, email: str) -> Tuple[bool, Optional[datetime]]:
        client: Optional[redis_async.Redis] = None
        if self._use_redis:
            client = await _get_redis_lockout_client()

        if client is not None:
            try:
                return await self._check_lockout_redis(client, email)
            except Exception as exc:
                logger.warning("Account lockout Redis check failed, using memory: %s", exc)

        return self._check_lockout_memory(email)

    def _record_failed_attempt_memory(self, email: str) -> bool:
        identifier = self._get_identifier(email)
        now = datetime.utcnow()
        self._cleanup_old_entries(identifier)
        self.attempt_history[identifier].append((now, False))

        failed_attempts = sum(
            1 for _, success in self.attempt_history[identifier] if not success
        )

        if failed_attempts >= self.max_failed_attempts:
            lockout_until = now + self.lockout_duration
            self.locked_accounts[identifier] = lockout_until

            logger.warning(
                "Account locked due to %s failed attempts: %s - unlocks at %s",
                failed_attempts,
                email,
                lockout_until,
            )

            return True

        return False

    async def _record_failed_attempt_redis(
        self,
        client: redis_async.Redis,
        email: str,
    ) -> bool:
        fail_key, lock_key = self._fail_lock_keys(self._get_identifier(email))
        now_ts = time.time()
        window_sec = int(self.reset_window.total_seconds())
        lock_secs = int(self.lockout_duration.total_seconds())
        lock_until = now_ts + lock_secs
        lock_ttl = lock_secs + 30
        member = f"{now_ts:.6f}:{secrets.token_hex(8)}"
        expire_pad = max(60, window_sec + 30)

        raw = await client.eval(
            _RECORD_FAIL_LUA,
            2,
            fail_key,
            lock_key,
            str(now_ts),
            str(window_sec),
            str(self.max_failed_attempts),
            str(lock_until),
            str(lock_ttl),
            member,
            str(expire_pad),
        )

        should_lock = int(raw[0]) == 1
        failed_count = int(raw[1])

        if should_lock:
            logger.warning(
                "Account locked due to %s failed attempts: %s",
                failed_count,
                email,
            )

        return should_lock

    async def record_failed_attempt(self, email: str) -> bool:
        client: Optional[redis_async.Redis] = None
        if self._use_redis:
            client = await _get_redis_lockout_client()

        if client is not None:
            try:
                return await self._record_failed_attempt_redis(client, email)
            except Exception as exc:
                logger.warning("Account lockout Redis record_failed failed, using memory: %s", exc)

        return self._record_failed_attempt_memory(email)

    def _record_successful_attempt_memory(self, email: str) -> None:
        identifier = self._get_identifier(email)
        now = datetime.utcnow()
        self.attempt_history[identifier].append((now, True))

        if identifier in self.locked_accounts:
            del self.locked_accounts[identifier]
            logger.info(
                "Account lockout cleared after successful login: %s",
                email,
            )

        self._cleanup_old_entries(identifier)

    async def _record_successful_attempt_redis(
        self,
        client: redis_async.Redis,
        email: str,
    ) -> None:
        fail_key, lock_key = self._fail_lock_keys(self._get_identifier(email))
        deleted = await client.delete(fail_key, lock_key)
        if deleted:
            logger.info(
                "Account lockout cleared after successful login (Redis): %s",
                email,
            )

    async def record_successful_attempt(self, email: str) -> None:
        client: Optional[redis_async.Redis] = None
        if self._use_redis:
            client = await _get_redis_lockout_client()

        if client is not None:
            try:
                await self._record_successful_attempt_redis(client, email)
                return
            except Exception as exc:
                logger.warning(
                    "Account lockout Redis record_success failed, using memory: %s",
                    exc,
                )

        self._record_successful_attempt_memory(email)

    def _get_remaining_attempts_memory(self, email: str) -> int:
        identifier = self._get_identifier(email)

        is_locked, _ = self._check_lockout_memory(email)
        if is_locked:
            return 0

        self._cleanup_old_entries(identifier)

        failed_attempts = sum(
            1 for _, success in self.attempt_history[identifier] if not success
        )

        return max(0, self.max_failed_attempts - failed_attempts)

    async def _get_remaining_attempts_redis(
        self,
        client: redis_async.Redis,
        identifier: str,
    ) -> int:
        _, lock_key = self._fail_lock_keys(identifier)
        raw = await client.get(lock_key)
        if raw is not None:
            try:
                expiry_ts = float(raw)
                if time.time() < expiry_ts:
                    return 0
            except (TypeError, ValueError):
                pass

        fail_key, _ = self._fail_lock_keys(identifier)
        now_ts = time.time()
        window_sec = int(self.reset_window.total_seconds())
        await client.zremrangebyscore(fail_key, "-inf", now_ts - window_sec)
        failed_attempts = await client.zcard(fail_key)
        return max(0, self.max_failed_attempts - int(failed_attempts))

    async def get_remaining_attempts(self, email: str) -> int:
        client: Optional[redis_async.Redis] = None
        if self._use_redis:
            client = await _get_redis_lockout_client()

        if client is not None:
            try:
                return await self._get_remaining_attempts_redis(
                    client, self._get_identifier(email)
                )
            except Exception as exc:
                logger.warning("Account lockout Redis remaining failed, using memory: %s", exc)

        return self._get_remaining_attempts_memory(email)


_account_lockout_manager: Optional[AccountLockoutManager] = None


def get_account_lockout_manager() -> AccountLockoutManager:
    """Return the global account lockout manager instance."""
    global _account_lockout_manager
    if _account_lockout_manager is None:
        _account_lockout_manager = AccountLockoutManager()
    return _account_lockout_manager

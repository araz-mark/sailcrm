"""Cache-aside helpers for eligible lead CRM reads.

Does not publish tenant events. Live updates remain in `backend/libs/events/tenant_events.py`.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional, Sequence, TypeVar
from uuid import UUID

from backend.libs.cache.lead_cache_keys import LeadCacheKeys, LeadCacheSection
from backend.libs.cache.redis_client import RedisClient
from backend.libs.common.config import get_config

logger = logging.getLogger(__name__)

T = TypeVar("T")

_ACTIVE_STATUS = "active"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def is_lead_cache_eligible(
    *,
    active_status: str | None,
    created_at: datetime | None,
    max_age_days: int,
    now: Optional[datetime] = None,
) -> bool:
    """Return True when an active lead was created within the configured window."""
    if active_status is None or created_at is None:
        return False
    status = active_status.value if hasattr(active_status, "value") else str(active_status)
    if status.strip().lower() != _ACTIVE_STATUS:
        return False
    current = _as_utc(now or _utcnow())
    created = _as_utc(created_at)
    return created >= current - timedelta(days=max_age_days)


@dataclass(frozen=True)
class LeadEligibility:
    """Minimal lead fields needed to decide cache writes."""

    lead_id: UUID
    tenant_id: str
    active_status: str
    created_at: datetime

    def is_eligible(self, max_age_days: int, now: Optional[datetime] = None) -> bool:
        return is_lead_cache_eligible(
            active_status=self.active_status,
            created_at=self.created_at,
            max_age_days=max_age_days,
            now=now,
        )


class LeadCacheService:
    """JSON cache-aside for lead-scoped CRM payloads."""

    def __init__(self) -> None:
        config = get_config()
        self._settings = config.lead_cache
        env = getattr(config.application.environment, "value", str(config.application.environment))
        self._keys = LeadCacheKeys(str(env))
        self._redis = RedisClient()

    @property
    def enabled(self) -> bool:
        return bool(self._settings.enabled)

    @property
    def max_lead_age_days(self) -> int:
        return int(self._settings.max_lead_age_days)

    @property
    def message_window_days(self) -> int:
        return int(self._settings.message_window_days)

    @property
    def max_cached_messages(self) -> int:
        return int(self._settings.max_cached_messages)

    def is_eligible(
        self,
        *,
        active_status: str | None,
        created_at: datetime | None,
    ) -> bool:
        return is_lead_cache_eligible(
            active_status=active_status,
            created_at=created_at,
            max_age_days=self.max_lead_age_days,
        )

    def ttl_for(self, section: LeadCacheSection) -> int:
        mapping = {
            LeadCacheSection.SUMMARY: self._settings.ttl_summary_seconds,
            LeadCacheSection.QUERY: self._settings.ttl_query_seconds,
            LeadCacheSection.WORKSPACE: self._settings.ttl_workspace_seconds,
            LeadCacheSection.CALC_REQ: self._settings.ttl_workspace_seconds,
            LeadCacheSection.OPTIONS: self._settings.ttl_options_seconds,
            LeadCacheSection.NOTES: self._settings.ttl_notes_seconds,
            LeadCacheSection.DOCUMENTS: self._settings.ttl_documents_seconds,
            LeadCacheSection.QUOTATIONS: self._settings.ttl_quotations_seconds,
            LeadCacheSection.WHATSAPP_RECENT: self._settings.ttl_messages_seconds,
        }
        return int(mapping.get(section, self._settings.ttl_summary_seconds))

    async def get_section(
        self,
        tenant_id: str,
        lead_id: UUID | str,
        section: LeadCacheSection,
    ) -> Optional[Any]:
        if not self.enabled:
            return None
        key = self._keys.lead_section(tenant_id, lead_id, section)
        return await self._get_json(key)

    async def set_section(
        self,
        tenant_id: str,
        lead_id: UUID | str,
        section: LeadCacheSection,
        value: Any,
        *,
        ttl: Optional[int] = None,
    ) -> None:
        if not self.enabled:
            return
        key = self._keys.lead_section(tenant_id, lead_id, section)
        expiry = ttl if ttl is not None else self.ttl_for(section)
        await self._set_json(key, value, expiry)
        await self._index_key(tenant_id, lead_id, key, expiry)

    async def get_channel_recent(self, tenant_id: str, channel_id: UUID | str) -> Optional[Any]:
        if not self.enabled:
            return None
        return await self._get_json(self._keys.channel_recent(tenant_id, channel_id))

    async def set_channel_recent(
        self,
        tenant_id: str,
        channel_id: UUID | str,
        lead_id: UUID | str,
        value: Any,
    ) -> None:
        if not self.enabled:
            return
        key = self._keys.channel_recent(tenant_id, channel_id)
        ttl = int(self._settings.ttl_messages_seconds)
        await self._set_json(key, value, ttl)
        await self._index_key(tenant_id, lead_id, key, ttl)

    async def get_or_set_section(
        self,
        *,
        tenant_id: str,
        lead_id: UUID | str,
        section: LeadCacheSection,
        eligible: bool,
        loader: Callable[[], Awaitable[T]],
        ttl: Optional[int] = None,
    ) -> T:
        """Return cached JSON on hit; otherwise load, optionally cache, and return."""
        if self.enabled:
            cached = await self.get_section(tenant_id, lead_id, section)
            if cached is not None:
                return cached  # type: ignore[return-value]
        data = await loader()
        if eligible:
            payload = data
            if hasattr(data, "model_dump"):
                payload = data.model_dump(mode="json")
            await self.set_section(tenant_id, lead_id, section, payload, ttl=ttl)
        return data

    async def invalidate_sections(
        self,
        tenant_id: str,
        lead_id: UUID | str,
        *sections: LeadCacheSection,
    ) -> None:
        if not self.enabled or not sections:
            return
        keys = [self._keys.lead_section(tenant_id, lead_id, section) for section in sections]
        await self._redis.delete_many(keys)
        await self._drop_index_members(tenant_id, lead_id, keys)

    async def invalidate_lead(self, tenant_id: str, lead_id: UUID | str) -> None:
        """Delete every indexed cache key for a lead."""
        if not self.enabled:
            return
        index_key = self._keys.lead_index(tenant_id, lead_id)
        members = await self._redis.smembers(index_key)
        keys = list(members) if members else []
        keys.append(index_key)
        for section in LeadCacheSection:
            keys.append(self._keys.lead_section(tenant_id, lead_id, section))
        await self._redis.delete_many(keys)

    async def invalidate_channel(
        self,
        tenant_id: str,
        channel_id: UUID | str,
        lead_id: Optional[UUID | str] = None,
    ) -> None:
        if not self.enabled:
            return
        key = self._keys.channel_recent(tenant_id, channel_id)
        await self._redis.delete(key)
        if lead_id is not None:
            await self._drop_index_members(tenant_id, lead_id, [key])

    async def load_eligibility(
        self,
        tenant_id: str,
        lead_id: UUID | str,
    ) -> Optional[LeadEligibility]:
        """Load active_status + created_at from Postgres (not Redis)."""
        try:
            from backend.libs.db.connection import get_db_connection

            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT id, tenant_id, active_status, created_at
                        FROM leads
                        WHERE id = %s AND tenant_id = %s
                        LIMIT 1
                        """,
                        (lead_id, tenant_id),
                    )
                    row = await cur.fetchone()
                    if not row:
                        return None
                    created_at = row["created_at"]
                    if isinstance(created_at, datetime):
                        created = created_at
                    else:
                        created = datetime.fromisoformat(str(created_at))
                    return LeadEligibility(
                        lead_id=UUID(str(row["id"])),
                        tenant_id=str(row["tenant_id"]),
                        active_status=str(row["active_status"]),
                        created_at=created,
                    )
        except Exception as exc:
            logger.debug("Lead cache eligibility lookup skipped: %s", exc)
            return None

    async def _get_json(self, key: str) -> Optional[Any]:
        raw = await self._redis.get(key)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (TypeError, json.JSONDecodeError) as exc:
            logger.debug("Lead cache JSON decode failed key=%s: %s", key, exc)
            return None

    async def _set_json(self, key: str, value: Any, ttl: int) -> None:
        try:
            payload = json.dumps(value, default=str)
        except (TypeError, ValueError) as exc:
            logger.debug("Lead cache JSON encode failed key=%s: %s", key, exc)
            return
        await self._redis.set(key, payload, ex=ttl)

    async def _index_key(
        self,
        tenant_id: str,
        lead_id: UUID | str,
        key: str,
        ttl: int,
    ) -> None:
        index_key = self._keys.lead_index(tenant_id, lead_id)
        await self._redis.sadd(index_key, key)
        await self._redis.expire(index_key, max(ttl, self._settings.ttl_summary_seconds))

    async def _drop_index_members(
        self,
        tenant_id: str,
        lead_id: UUID | str,
        keys: Sequence[str],
    ) -> None:
        index_key = self._keys.lead_index(tenant_id, lead_id)
        if keys:
            await self._redis.srem(index_key, *keys)


_lead_cache: Optional[LeadCacheService] = None


def get_lead_cache() -> LeadCacheService:
    """Return process-wide LeadCacheService singleton."""
    global _lead_cache
    if _lead_cache is None:
        _lead_cache = LeadCacheService()
    return _lead_cache

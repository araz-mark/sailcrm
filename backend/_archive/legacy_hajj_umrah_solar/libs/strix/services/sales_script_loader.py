"""
Merge platform defaults, industry playbook, and tenant overrides into ``EffectiveScript``.

No LLM calls — configuration only (Phase 2).
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional, Tuple

from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.libs.strix.adapters.industry_playbook_adapter import IndustryPlaybookAdapter
from backend.libs.strix.adapters.tenant_sales_script_adapter import TenantSalesScriptAdapter
from backend.libs.strix.domain.sales_script_models import (
    PLATFORM_DEFAULTS,
    EffectiveScript,
    EffectiveScriptSource,
    SalesScript,
    merge_script_layers,
    parse_sales_script,
)
from backend.libs.strix.services.industry_playbooks import (
    DEFAULT_INDUSTRY_KEY,
    get_playbook,
    resolve_industry_key as map_tenant_industry_to_playbook_key,
)

logger = get_logger("backend.libs.strix.sales_script_loader")

_CACHE_TTL_SECONDS = 300

_effective_cache: Dict[str, Tuple[float, EffectiveScript]] = {}


class SalesScriptLoader:
    """Build validated ``EffectiveScript`` for a tenant (cached per request TTL)."""

    def __init__(
        self,
        *,
        industry_adapter: Optional[IndustryPlaybookAdapter] = None,
        tenant_adapter: Optional[TenantSalesScriptAdapter] = None,
        cache_ttl_seconds: int = _CACHE_TTL_SECONDS,
    ) -> None:
        self._industry = industry_adapter or IndustryPlaybookAdapter()
        self._tenant = tenant_adapter or TenantSalesScriptAdapter()
        self._cache_ttl = cache_ttl_seconds

    @staticmethod
    def invalidate_cache(tenant_id: str) -> None:
        """Drop cached effective script after tenant dashboard edits."""
        _effective_cache.pop(tenant_id, None)

    @staticmethod
    def resolve_industry_key(tenant_industry: Optional[str]) -> str:
        """Map ``tenants.tenant_industry`` enum label to playbook slug."""
        return map_tenant_industry_to_playbook_key(tenant_industry)

    async def get_effective_script(self, tenant_id: str) -> EffectiveScript:
        """
        Return merged script for ``tenant_id``.

        Merge order: platform defaults → industry → tenant ``sales_script``.
        Invalid tenant JSON falls back to platform + industry only.
        """
        now = time.monotonic()
        cached = _effective_cache.get(tenant_id)
        if cached and (now - cached[0]) < self._cache_ttl:
            return cached[1]

        effective = await self._build_effective_script(tenant_id)
        _effective_cache[tenant_id] = (now, effective)
        return effective

    async def _build_effective_script(self, tenant_id: str) -> EffectiveScript:
        tenant_industry = await self._fetch_tenant_industry(tenant_id)
        industry_key = map_tenant_industry_to_playbook_key(tenant_industry)

        # Fallback: if DB lookup failed, trust the key already stored in tenant_settings
        tenant_patch = await self._tenant.get_sales_script(tenant_id)
        if tenant_industry is None:
            patch_key = tenant_patch.get("industry_key") if isinstance(tenant_patch, dict) else None
            if patch_key and patch_key != DEFAULT_INDUSTRY_KEY:
                industry_key = patch_key
                logger.warning(
                    "sales_script_loader.industry_key_fallback tenant=%s "
                    "tenant_industry_lookup_failed — using tenant_patch.industry_key=%s",
                    tenant_id,
                    industry_key,
                )

        industry_script, industry_source = await self._load_industry_script(industry_key)
        if industry_script is None:
            industry_script = self._fallback_industry_script(industry_key)
            industry_source = "platform_default"

        merged_dict, tenant_applied, tenant_valid = merge_script_layers(
            PLATFORM_DEFAULTS,
            industry_script.model_dump(mode="json"),
            tenant_patch,
        )
        merged_dict["industry_key"] = industry_key
        script = parse_sales_script(merged_dict)

        if script is None:
            script = industry_script

        source = EffectiveScriptSource(
            industry_key=industry_key,
            industry_source=industry_source,
            tenant_override_applied=tenant_applied,
            tenant_override_valid=tenant_valid,
            platform_defaults_applied=True,
            tenant_industry_raw=tenant_industry,
        )
        return EffectiveScript(script=script, source=source)

    async def _load_industry_script(
        self,
        industry_key: str,
    ) -> Tuple[Optional[SalesScript], str]:
        db_script = await self._industry.get_by_key(industry_key)
        if db_script is not None:
            return db_script, "database"

        raw = get_playbook(industry_key)
        if raw:
            parsed = parse_sales_script(raw)
            if parsed is not None:
                return parsed, "in_code"
        return None, "in_code"

    @staticmethod
    def _fallback_industry_script(industry_key: str) -> SalesScript:
        raw = get_playbook(DEFAULT_INDUSTRY_KEY) or PLATFORM_DEFAULTS
        parsed = parse_sales_script(raw if isinstance(raw, dict) else {})
        assert parsed is not None
        return parsed.model_copy(update={"industry_key": industry_key})

    async def _fetch_tenant_industry(self, tenant_id: str) -> Optional[str]:
        """Fetch tenant_industry enum label from the tenants table.

        The connection pool returns dict rows (``dict_row`` factory), so we
        access columns by name, not by index.
        """
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT tenant_industry::text AS tenant_industry
                        FROM tenants
                        WHERE tenant_id = %s
                        LIMIT 1
                        """,
                        (tenant_id,),
                    )
                    row = await cur.fetchone()
            # row is a dict when dict_row factory is active, a tuple otherwise
            if isinstance(row, dict):
                raw = row.get("tenant_industry")
            else:
                raw = row[0] if row else None
            value = str(raw) if raw else None
            logger.info(
                "sales_script_loader.tenant_industry tenant=%s raw_value=%s",
                tenant_id,
                value,
            )
            return value
        except Exception as exc:
            logger.warning(
                "sales_script_loader.tenant_industry_lookup_failed tenant=%s error=%s",
                tenant_id,
                exc,
            )
        return None

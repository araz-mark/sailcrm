"""
Dashboard API for ``tenant_settings`` (sales script + integrations + industry view).
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

from backend.libs.strix.adapters.industry_playbook_adapter import IndustryPlaybookAdapter
from backend.libs.strix.adapters.tenant_integrations_adapter import TenantIntegrationsAdapter
from backend.libs.strix.adapters.tenant_sales_script_adapter import TenantSalesScriptAdapter
from backend.libs.strix.domain.sales_script_models import parse_sales_script
from backend.libs.strix.services.industry_playbooks import (
    INDUSTRY_PLAYBOOK_DISPLAY_NAMES,
    resolve_industry_key,
)
from backend.libs.db.connection import get_db_connection
from backend.libs.strix.services.sales_script_loader import SalesScriptLoader

logger = logging.getLogger(__name__)


async def _fetch_tenant_industry_label(tenant_id: str) -> Optional[str]:
    async with get_db_connection(tenant_id) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT tenant_industry FROM tenants WHERE tenant_id = %s LIMIT 1",
                (tenant_id,),
            )
            row = await cur.fetchone()
    if not row:
        return None
    return row["tenant_industry"] if isinstance(row, dict) else row[0]


class TenantSettingsApiService:
    """Orchestrates tenant chat configuration for the settings dashboard."""

    def __init__(self) -> None:
        self._sales_script = TenantSalesScriptAdapter()
        self._integrations = TenantIntegrationsAdapter()
        self._industry = IndustryPlaybookAdapter()
        self._loader = SalesScriptLoader()

    async def get_sales_script(self, tenant_id: str) -> Dict[str, Any]:
        """Return tenant ``sales_script`` JSON (may be partial)."""
        raw = await self._sales_script.get_sales_script(tenant_id)
        script = parse_sales_script(raw)
        return {
            "sales_script": raw,
            "valid": script is not None,
        }

    async def patch_sales_script(
        self,
        tenant_id: str,
        patch: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Deep-merge dashboard patch into ``sales_script``."""
        t0 = time.perf_counter()
        logger.info(
            "patch_sales_script start tenant_id=%s patch_keys=%s",
            tenant_id,
            sorted(patch.keys()),
        )
        merged = await self._sales_script.upsert_sales_script(tenant_id, patch)
        logger.info(
            "patch_sales_script persisted tenant_id=%s elapsed_ms=%.1f",
            tenant_id,
            (time.perf_counter() - t0) * 1000,
        )
        SalesScriptLoader.invalidate_cache(tenant_id)
        t_validate = time.perf_counter()
        script = parse_sales_script(merged)
        logger.info(
            "patch_sales_script done tenant_id=%s valid=%s validate_ms=%.1f total_ms=%.1f",
            tenant_id,
            script is not None,
            (time.perf_counter() - t_validate) * 1000,
            (time.perf_counter() - t0) * 1000,
        )
        return {
            "sales_script": merged,
            "valid": script is not None,
        }

    async def get_integrations(self, tenant_id: str) -> Dict[str, Any]:
        return await self._integrations.get_integrations(tenant_id)

    async def patch_integrations(
        self,
        tenant_id: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        return await self._integrations.upsert_integrations(
            tenant_id,
            llm_provider=payload.get("llm_provider"),
            llm_model=payload.get("llm_model"),
            llm_api_key=payload.get("llm_api_key"),
            clear_llm_api_key=bool(payload.get("clear_llm_api_key")),
            calendar_provider=payload.get("calendar_provider"),
            calendar_creds=payload.get("calendar_creds"),
            clear_calendar_creds=bool(payload.get("clear_calendar_creds")),
            crm_provider=payload.get("crm_provider"),
            crm_api_key=payload.get("crm_api_key"),
            clear_crm_api_key=bool(payload.get("clear_crm_api_key")),
            scheduling_link_url=payload.get("scheduling_link_url"),
        )

    async def get_industry_playbook_view(self, tenant_id: str) -> Dict[str, Any]:
        """Resolved industry template for the tenant (read-only dashboard)."""
        effective = await self._loader.get_effective_script(tenant_id)
        tenant_industry = await _fetch_tenant_industry_label(tenant_id)
        industry_key = effective.industry_key
        display_name = INDUSTRY_PLAYBOOK_DISPLAY_NAMES.get(
            industry_key,
            industry_key.replace("_", " ").title(),
        )

        industry_script = await self._industry.get_by_key(industry_key)
        if industry_script is None:
            industry_script = effective.script

        industry_source = effective.source.industry_source
        tenant_patch = await self._sales_script.get_sales_script(tenant_id)

        return {
            "tenant_industry": tenant_industry,
            "industry_key": industry_key,
            "display_name": display_name,
            "industry_source": industry_source,
            "industry_playbook": industry_script.model_dump(mode="json"),
            "tenant_override_applied": effective.source.tenant_override_applied,
            "tenant_override_valid": effective.source.tenant_override_valid,
            "has_tenant_sales_script": bool(tenant_patch),
            "merge_order": [
                "Platform defaults (StrixSol)",
                f"Industry playbook: {display_name} ({industry_key})",
                "Your overrides (Sales script settings page)",
            ],
        }


_api_service: Optional[TenantSettingsApiService] = None


def get_tenant_settings_api_service() -> TenantSettingsApiService:
    global _api_service
    if _api_service is None:
        _api_service = TenantSettingsApiService()
    return _api_service

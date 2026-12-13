"""
Read/update non-JSONB integration columns on ``tenant_settings`` (LLM, calendar, CRM).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from backend.libs.common.secrets_crypto import encrypt_secret
from backend.libs.db.connection import get_db_connection

logger = logging.getLogger(__name__)

_INTEGRATION_COLUMNS = (
    "llm_provider",
    "llm_model",
    "llm_api_key_enc",
    "calendar_provider",
    "calendar_creds_enc",
    "crm_provider",
    "crm_api_key_enc",
    "scheduling_link_url",
)


class TenantIntegrationsAdapter:
    """Tenant-scoped integration settings (secrets never returned decrypted)."""

    async def get_integrations(self, tenant_id: str) -> Dict[str, Any]:
        """Return integration fields; ``*_configured`` flags instead of secrets."""
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT
                        llm_provider,
                        llm_model,
                        llm_api_key_enc,
                        calendar_provider,
                        calendar_creds_enc,
                        crm_provider,
                        crm_api_key_enc,
                        scheduling_link_url,
                        updated_at
                    FROM tenant_settings
                    WHERE tenant_id = %s
                    LIMIT 1
                    """,
                    (tenant_id,),
                )
                row = await cur.fetchone()

        if not row:
            return {
                "llm_provider": None,
                "llm_model": None,
                "llm_api_key_configured": False,
                "calendar_provider": None,
                "calendar_creds_configured": False,
                "crm_provider": None,
                "crm_api_key_configured": False,
                "scheduling_link_url": None,
                "updated_at": None,
            }

        data = row if isinstance(row, dict) else dict(zip(_INTEGRATION_COLUMNS + ("updated_at",), row))
        return {
            "llm_provider": data.get("llm_provider"),
            "llm_model": data.get("llm_model"),
            "llm_api_key_configured": bool(data.get("llm_api_key_enc")),
            "calendar_provider": data.get("calendar_provider"),
            "calendar_creds_configured": bool(data.get("calendar_creds_enc")),
            "crm_provider": data.get("crm_provider"),
            "crm_api_key_configured": bool(data.get("crm_api_key_enc")),
            "scheduling_link_url": data.get("scheduling_link_url"),
            "updated_at": data.get("updated_at").isoformat() if data.get("updated_at") else None,
        }

    async def upsert_integrations(
        self,
        tenant_id: str,
        *,
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        llm_api_key: Optional[str] = None,
        clear_llm_api_key: bool = False,
        calendar_provider: Optional[str] = None,
        calendar_creds: Optional[str] = None,
        clear_calendar_creds: bool = False,
        crm_provider: Optional[str] = None,
        crm_api_key: Optional[str] = None,
        clear_crm_api_key: bool = False,
        scheduling_link_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Patch integration columns; encrypt secrets when provided."""
        await self._ensure_row(tenant_id)

        update_llm_key = clear_llm_api_key or (llm_api_key is not None and bool(llm_api_key.strip()))
        update_cal = clear_calendar_creds or (calendar_creds is not None and bool(calendar_creds.strip()))
        update_crm = clear_crm_api_key or (crm_api_key is not None and bool(crm_api_key.strip()))

        llm_key_enc: Optional[str] = None
        if clear_llm_api_key:
            llm_key_enc = None
        elif llm_api_key and llm_api_key.strip():
            llm_key_enc = encrypt_secret(llm_api_key.strip())

        cal_enc: Optional[str] = None
        if clear_calendar_creds:
            cal_enc = None
        elif calendar_creds and calendar_creds.strip():
            cal_enc = encrypt_secret(calendar_creds.strip())

        crm_key_enc: Optional[str] = None
        if clear_crm_api_key:
            crm_key_enc = None
        elif crm_api_key and crm_api_key.strip():
            crm_key_enc = encrypt_secret(crm_api_key.strip())

        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE tenant_settings
                    SET
                        llm_provider = COALESCE(%s, llm_provider),
                        llm_model = COALESCE(%s, llm_model),
                        llm_api_key_enc = CASE WHEN %s THEN %s ELSE llm_api_key_enc END,
                        calendar_provider = COALESCE(%s, calendar_provider),
                        calendar_creds_enc = CASE WHEN %s THEN %s ELSE calendar_creds_enc END,
                        crm_provider = COALESCE(%s, crm_provider),
                        crm_api_key_enc = CASE WHEN %s THEN %s ELSE crm_api_key_enc END,
                        scheduling_link_url = COALESCE(%s, scheduling_link_url),
                        updated_at = now()
                    WHERE tenant_id = %s
                    """,
                    (
                        llm_provider,
                        llm_model,
                        update_llm_key,
                        llm_key_enc,
                        calendar_provider,
                        update_cal,
                        cal_enc,
                        crm_provider,
                        update_crm,
                        crm_key_enc,
                        scheduling_link_url,
                        tenant_id,
                    ),
                )
            await conn.commit()

        return await self.get_integrations(tenant_id)

    async def _ensure_row(self, tenant_id: str) -> None:
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO tenant_settings (tenant_id, sales_script)
                    VALUES (%s, '{}'::jsonb)
                    ON CONFLICT (tenant_id) DO NOTHING
                    """,
                    (tenant_id,),
                )
            await conn.commit()

"""
CRUD for per-tenant ``tenant_settings.sales_script`` JSONB overrides.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

from psycopg.types.json import Json

from backend.libs.db.connection import get_db_connection
from backend.libs.strix.domain.sales_script_models import deep_merge_dicts

logger = logging.getLogger(__name__)


def _sales_script_from_row(row: Any) -> Optional[Dict[str, Any]]:
    """Read ``sales_script`` from a psycopg ``dict_row`` or tuple row."""
    if not row:
        return None
    if isinstance(row, dict):
        raw = row.get("sales_script")
    else:
        raw = row[0]
    if raw is None:
        return None
    return raw if isinstance(raw, dict) else None


class TenantSalesScriptAdapter:
    """Tenant-scoped sales script patch storage (RLS via ``get_db_connection``)."""

    async def get_sales_script(self, tenant_id: str) -> Dict[str, Any]:
        """Return ``sales_script`` JSONB or ``{}`` if no row exists."""
        t0 = time.perf_counter()
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT sales_script
                    FROM tenant_settings
                    WHERE tenant_id = %s
                    LIMIT 1
                    """,
                    (tenant_id,),
                )
                row = await cur.fetchone()
        script = _sales_script_from_row(row) or {}
        logger.info(
            "tenant_sales_script.get tenant_id=%s found=%s elapsed_ms=%.1f",
            tenant_id,
            bool(script),
            (time.perf_counter() - t0) * 1000,
        )
        return script

    async def upsert_sales_script(self, tenant_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        """
        Deep-merge ``patch`` into existing ``sales_script`` and persist.

        Creates ``tenant_settings`` row if missing.
        """
        t0 = time.perf_counter()
        merged: Dict[str, Any]
        saved: Dict[str, Any]

        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                t_select = time.perf_counter()
                await cur.execute(
                    """
                    SELECT sales_script
                    FROM tenant_settings
                    WHERE tenant_id = %s
                    LIMIT 1
                    """,
                    (tenant_id,),
                )
                existing_row = await cur.fetchone()
                existing = _sales_script_from_row(existing_row) or {}
                logger.info(
                    "tenant_sales_script.upsert_select tenant_id=%s had_row=%s elapsed_ms=%.1f",
                    tenant_id,
                    bool(existing),
                    (time.perf_counter() - t_select) * 1000,
                )

                merged = deep_merge_dicts(existing, patch or {})

                t_write = time.perf_counter()
                await cur.execute(
                    """
                    INSERT INTO tenant_settings (tenant_id, sales_script, updated_at)
                    VALUES (%s, %s, now())
                    ON CONFLICT (tenant_id) DO UPDATE
                    SET sales_script = EXCLUDED.sales_script,
                        updated_at = now()
                    RETURNING sales_script
                    """,
                    (tenant_id, Json(merged)),
                )
                row = await cur.fetchone()
                logger.info(
                    "tenant_sales_script.upsert_write tenant_id=%s elapsed_ms=%.1f",
                    tenant_id,
                    (time.perf_counter() - t_write) * 1000,
                )
            await conn.commit()

        saved = _sales_script_from_row(row) or merged
        logger.info(
            "tenant_sales_script.upsert tenant_id=%s patch_keys=%s saved_keys=%s total_ms=%.1f",
            tenant_id,
            sorted((patch or {}).keys()),
            sorted(saved.keys()),
            (time.perf_counter() - t0) * 1000,
        )
        return saved

    async def ensure_settings_row(self, tenant_id: str) -> None:
        """Insert empty ``tenant_settings`` if absent (idempotent)."""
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

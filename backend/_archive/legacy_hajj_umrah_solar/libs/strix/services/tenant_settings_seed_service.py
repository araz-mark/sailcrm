"""
Seed ``tenant_settings.sales_script`` on tenant registration (Phase 5.3).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from psycopg.types.json import Json

from backend.libs.db.connection import get_db_connection
from backend.libs.strix.services.industry_playbooks import (
    get_playbook,
    resolve_industry_key,
)

logger = logging.getLogger(__name__)


async def seed_tenant_settings_sales_script(
    tenant_id: str,
    tenant_industry: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Insert ``tenant_settings`` with a full industry playbook copy (tenant-editable).

    Idempotent: no-op if a row already exists.
    """
    industry_key = resolve_industry_key(tenant_industry)
    playbook = get_playbook(industry_key) or get_playbook("study_visa") or {}

    async with get_db_connection(tenant_id) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT 1 FROM tenant_settings WHERE tenant_id = %s LIMIT 1
                """,
                (tenant_id,),
            )
            exists = await cur.fetchone()
            if exists:
                logger.debug("tenant_settings already exists tenant_id=%s", tenant_id)
                return playbook

            await cur.execute(
                """
                INSERT INTO tenant_settings (tenant_id, sales_script, updated_at)
                VALUES (%s, %s, now())
                ON CONFLICT (tenant_id) DO NOTHING
                """,
                (tenant_id, Json(playbook)),
            )
        await conn.commit()

    logger.info(
        "Seeded tenant_settings.sales_script tenant_id=%s industry_key=%s",
        tenant_id,
        industry_key,
    )
    return playbook

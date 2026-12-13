"""
Read platform industry playbooks from ``industry_playbooks`` (no tenant RLS).

Falls back to in-code registry when the table is empty or unavailable.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from backend.libs.db.connection import get_db_connection
from backend.libs.strix.domain.sales_script_models import SalesScript, parse_sales_script
from backend.libs.strix.services.industry_playbooks import get_playbook

logger = logging.getLogger(__name__)


class IndustryPlaybookAdapter:
    """Load validated ``SalesScript`` by ``industry_key``."""

    async def get_by_key(self, industry_key: str) -> Optional[SalesScript]:
        """
        Return active playbook for ``industry_key``.

        Order: database row → in-code ``INDUSTRY_PLAYBOOKS`` registry.
        """
        key = (industry_key or "").strip().lower()
        if not key:
            return None

        row = await self._fetch_from_db(key)
        if row is not None:
            script = parse_sales_script(row)
            if script is not None:
                return script
            logger.warning(
                "industry_playbooks row for %s failed validation; using in-code fallback",
                key,
            )

        raw = get_playbook(key)
        if raw is None:
            return None
        return parse_sales_script(raw)

    async def _fetch_from_db(self, industry_key: str) -> Optional[Dict[str, Any]]:
        """Query platform table without tenant context."""
        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT playbook
                        FROM industry_playbooks
                        WHERE industry_key = %s
                          AND is_active IS TRUE
                        ORDER BY version DESC
                        LIMIT 1
                        """,
                        (industry_key,),
                    )
                    row = await cur.fetchone()
            if not row:
                return None
            playbook = row[0]
            if isinstance(playbook, dict):
                return playbook
            return None
        except Exception as exc:
            logger.debug(
                "industry_playbooks lookup failed for %s: %s",
                industry_key,
                exc,
            )
            return None

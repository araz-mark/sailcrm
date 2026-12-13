"""Redis key builders for the lead CRM read cache.

Pub/sub channels (`ec:tenant:{tenant_id}:events`) are intentionally not defined here.
"""

from __future__ import annotations

from enum import Enum
from uuid import UUID


class LeadCacheSection(str, Enum):
    """Cacheable lead-scoped payload sections."""

    SUMMARY = "summary"
    QUERY = "query"
    WORKSPACE = "workspace"
    CALC_REQ = "calc_req"
    OPTIONS = "options"
    NOTES = "notes"
    DOCUMENTS = "documents"
    QUOTATIONS = "quotations"
    WHATSAPP_RECENT = "wa:recent"


class LeadCacheKeys:
    """Build tenant-scoped Redis keys for the lead cache."""

    def __init__(self, environment: str) -> None:
        self.environment = (environment or "development").strip().lower()

    def _prefix(self, tenant_id: str) -> str:
        return f"ht:{self.environment}:t:{tenant_id}"

    def lead_section(self, tenant_id: str, lead_id: UUID | str, section: LeadCacheSection | str) -> str:
        """Return `ht:{env}:t:{tenant}:lead:{lead_id}:{section}`."""
        value = section.value if isinstance(section, LeadCacheSection) else str(section)
        return f"{self._prefix(tenant_id)}:lead:{lead_id}:{value}"

    def channel_recent(self, tenant_id: str, channel_id: UUID | str) -> str:
        """Return the InternalChannels recent-message key."""
        return f"{self._prefix(tenant_id)}:channel:{channel_id}:recent"

    def lead_index(self, tenant_id: str, lead_id: UUID | str) -> str:
        """SET of all cache keys belonging to a lead (for bulk delete)."""
        return f"{self._prefix(tenant_id)}:lead:{lead_id}:keys"

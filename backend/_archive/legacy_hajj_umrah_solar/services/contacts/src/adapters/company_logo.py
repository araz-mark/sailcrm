"""Resolve the tenant company logo for the document header.

``company_profiles.logo_url`` keeps the *storage key*, never a signed URL, and
the bucket layout plus the signing rules belong to the settings service that
writes it (``services/settings/src/adapters/company_logo_storage.py``). The
proposal document only needs to *render* that logo, and it is reachable by every
lead collaborator while the settings company endpoint is admin-only - so the
contacts service reads the profile row itself and asks that one adapter for a
browser-ready URL.

A logo is decoration on an invoice: a storage outage must not stop a salesperson
from printing the document, so a failure is logged and the header falls back to
the company name.
"""

from __future__ import annotations

from typing import Optional

from backend.libs.common.logging import get_logger
from backend.services.settings.src.adapters.company_logo_storage import (
    get_company_logo_storage,
)

logger = get_logger(__name__)


async def company_logo_url(
    logo_url: Optional[str],
    *,
    tenant_id: str,
) -> Optional[str]:
    """Return a URL the document can render, or ``None`` when it cannot be signed."""
    if not logo_url:
        return None

    try:
        return await get_company_logo_storage().resolve_display_url(
            logo_url,
            tenant_id=tenant_id,
        )
    except Exception as exc:  # noqa: BLE001 - the logo is decorative, never fatal
        logger.warning(
            "Could not resolve the company logo tenant_id=%s: %s",
            tenant_id,
            exc,
        )
        return None

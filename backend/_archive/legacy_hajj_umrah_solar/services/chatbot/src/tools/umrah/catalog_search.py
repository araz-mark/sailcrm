"""Catalog search. Prices are copied from the package service response."""

from __future__ import annotations

from typing import Any

import httpx

from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.domains.umrah.schemas import SEARCH_CATALOG_PACKAGES
from backend.services.chatbot.src.integrations.catalog.client import CatalogClient

CATALOG_UNAVAILABLE = "catalog_unavailable"
_PRICE_FIELDS = (
    "price_double",
    "price_triple",
    "price_quad",
    "price_quint",
    "price_sharing",
)


def _package_view(item: dict[str, Any]) -> dict[str, Any]:
    """Keep the id, name, and prices that the list endpoint returned."""
    view: dict[str, Any] = {
        "id": str(item.get("id")),
        "name": item.get("package_name") or item.get("name"),
    }
    if item.get("currency") is not None:
        view["currency"] = item.get("currency")
    for field in _PRICE_FIELDS:
        if field in item and item[field] is not None:
            view[field] = item[field]
    if "price" in item and item["price"] is not None and "price_double" not in view:
        view["price"] = item["price"]
    return view


async def search_catalog_packages(
    payload: ToolCallInput,
    *,
    client: CatalogClient | None = None,
) -> dict[str, Any]:
    """Return package ids, names, and prices from the catalog list."""
    catalog = client or CatalogClient()
    try:
        response = await catalog.list_packages(
            tenant_id=payload.tenant_id,
            qualification=dict(payload.qualification),
        )
    except httpx.TimeoutException:
        return {
            "success": False,
            "tool": SEARCH_CATALOG_PACKAGES,
            "data": {"error_code": CATALOG_UNAVAILABLE},
        }
    if response.status_code >= 400:
        return {
            "success": False,
            "tool": SEARCH_CATALOG_PACKAGES,
            "data": {"error_code": CATALOG_UNAVAILABLE},
        }
    items = response.body.get("items") or []
    return {
        "success": True,
        "tool": SEARCH_CATALOG_PACKAGES,
        "data": {
            "pricing_context": payload.pricing_context,
            "packages": [
                _package_view(item) for item in items if isinstance(item, dict)
            ],
        },
    }

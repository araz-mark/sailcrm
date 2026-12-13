"""List ready-made Umrah packages from the package service."""

from __future__ import annotations

from typing import Any

from backend.libs.common.config import get_config
from backend.services.chatbot.src.integrations.http import (
    ServiceResponse,
    Transport,
    request_json,
)

CATALOG_SCOPE = "package:read"
LIST_PATH = "/api/v1/umrah-packages/internal/chatbot"


class CatalogClient:
    """Call the package list filtered by tenant and collected preferences."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        transport: Transport | None = None,
    ) -> None:
        configured = base_url or get_config().microservice.package_url
        self._base_url = configured.rstrip("/")
        self._transport = transport

    async def list_packages(
        self,
        *,
        tenant_id: str,
        qualification: dict[str, Any],
    ) -> ServiceResponse:
        """GET catalog packages for this tenant. Prices come from the response."""
        params: dict[str, Any] = {"tenant_id": tenant_id, "active": True}
        category = qualification.get("hotel_category")
        if category:
            params["package_category"] = category
        city = qualification.get("departure_city")
        if city:
            params["departure_city"] = city
        return await request_json(
            "GET",
            f"{self._base_url}{LIST_PATH}",
            params=params,
            target="package",
            scopes=[CATALOG_SCOPE],
            transport=self._transport,
        )

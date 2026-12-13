"""Create, update, and assign leads through the leads service."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from backend.libs.common.config import get_config
from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.integrations.http import (
    ServiceResponse,
    Transport,
    request_json,
)

CRM_SCOPE = "leads:write"
CREATE_PATH = "/api/v1/leads/internal/chatbot"

_LEAD_TYPES: dict[tuple[str, str | None], str] = {
    ("umrah", "custom"): "custom_umrah",
    ("umrah", "catalog"): "umrah_package",
    ("flight", None): "flight",
    ("flight", "flight"): "flight",
    ("visa", None): "visas",
    ("visa", "visa"): "visas",
    ("hotel", None): "hotel",
    ("hotel", "hotel"): "hotel",
}


def map_chatbot_lead_type(lead_type: str | None, sub_type: str | None) -> str:
    """Map a chatbot lead onto an existing LeadType value."""
    if not lead_type:
        raise ValueError("lead type is required")
    mapped = _LEAD_TYPES.get((lead_type, sub_type))
    if mapped is None and sub_type is None:
        mapped = _LEAD_TYPES.get((lead_type, lead_type))
    if mapped is None:
        raise ValueError(f"unsupported lead type {lead_type}/{sub_type}")
    return mapped


def lead_request_body(payload: ToolCallInput) -> dict[str, Any]:
    """Qualification snapshot and summary sent with a lead write."""
    name = (payload.phone_number or "").strip() or "WhatsApp customer"
    return {
        "tenant_id": payload.tenant_id,
        "customer_name": name,
        "phone": payload.phone_number,
        "lead_type": map_chatbot_lead_type(payload.lead_type, payload.sub_type),
        "qualification": dict(payload.qualification),
        "summary": dict(payload.summary),
    }


class CrmClient:
    """Call the leads create, update, and assign routes."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        transport: Transport | None = None,
    ) -> None:
        self._base_url = (base_url or get_config().microservice.api_gateway_url).rstrip(
            "/"
        )
        self._transport = transport

    async def create_lead(self, body: dict[str, Any]) -> ServiceResponse:
        """POST a new lead."""
        return await self._send("POST", CREATE_PATH, body)

    async def update_lead(
        self, lead_id: UUID | str, body: dict[str, Any]
    ) -> ServiceResponse:
        """PATCH an existing lead."""
        return await self._send("PATCH", f"{CREATE_PATH}/{lead_id}", body)

    async def assign_lead(
        self, lead_id: UUID | str, body: dict[str, Any]
    ) -> ServiceResponse:
        """POST assignment. The leads service applies its own routing rules."""
        return await self._send("POST", f"{CREATE_PATH}/{lead_id}/assign", body)

    async def _send(
        self,
        method: str,
        path: str,
        body: dict[str, Any],
    ) -> ServiceResponse:
        return await request_json(
            method,
            f"{self._base_url}{path}",
            body=body,
            target="leads",
            scopes=[CRM_SCOPE],
            transport=self._transport,
        )

"""Publish realtime WhatsApp events to tenant WebSocket subscribers."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

from backend.libs.events.tenant_events import publish_tenant_event


def _enum_value(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "value"):
        return str(value.value).lower()
    return str(value).lower()


def serialize_whatsapp_message(
    *,
    message_id: UUID | str,
    chat_id: UUID | str,
    lead_id: Optional[UUID | str],
    content: str,
    message_type: Any,
    sender_type: Any,
    direction: Any,
    external_id: Optional[str],
    status: str,
    created_at: Any,
    sender_id: Optional[UUID | str] = None,
    metadata_json: Any = None,
) -> dict[str, Any]:
    """Build the API-shaped message payload for the CRM WebSocket."""
    if isinstance(metadata_json, dict):
        meta_str: Optional[str] = json.dumps(metadata_json)
    elif isinstance(metadata_json, str):
        meta_str = metadata_json
    else:
        meta_str = None

    created = created_at
    if hasattr(created, "isoformat"):
        created = created.isoformat()
    elif created is None:
        created = datetime.now(timezone.utc).isoformat()

    return {
        "id": str(message_id),
        "chat_id": str(chat_id),
        "lead_id": str(lead_id) if lead_id else None,
        "content": content,
        "message_type": _enum_value(message_type),
        "sender_type": _enum_value(sender_type),
        "direction": _enum_value(direction),
        "external_id": external_id,
        "status": status,
        "created_at": created,
        "sender_id": str(sender_id) if sender_id else None,
        "metadata_json": meta_str,
    }


async def publish_whatsapp_message_created(
    tenant_id: str,
    message: dict[str, Any],
    *,
    target_user_id: Optional[str] = None,
) -> None:
    """Broadcast a new WhatsApp message for live lead-drawer updates."""
    lead_id = message.get("lead_id")
    preview = " ".join(str(message.get("content") or "").split())
    if len(preview) > 120:
        preview = f"{preview[:119]}…"
    if not preview:
        preview = f"New {message.get('message_type') or 'WhatsApp'} message"

    direction = str(message.get("direction") or "").lower()
    title = "WhatsApp message received" if direction == "inbound" else "WhatsApp message sent"
    link = f"/leads?leadId={lead_id}" if lead_id else "/leads"

    await publish_tenant_event(
        tenant_id,
        {
            "type": "whatsapp.message_created",
            "title": title,
            "body": preview,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "link": link,
            "target_user_id": target_user_id,
            "data": {
                "lead_id": lead_id,
                "message": message,
            },
        },
    )

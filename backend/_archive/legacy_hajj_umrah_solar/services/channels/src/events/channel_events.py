"""Publish realtime channel events to tenant WebSocket subscribers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

from backend.libs.events.tenant_events import publish_tenant_event
from backend.services.channels.src.api.schemas import ChannelMessageResponse


def _message_preview(body: str, *, max_len: int = 120) -> str:
    cleaned = " ".join(body.split())
    if len(cleaned) <= max_len:
        return cleaned
    return f"{cleaned[: max_len - 1]}…"


def _serialize_message(message: ChannelMessageResponse) -> dict[str, Any]:
    return message.model_dump(mode="json")


def _channel_link(*, lead_id: UUID, package_option_id: Optional[UUID]) -> str:
    link = f"/leads?leadId={lead_id}"
    if package_option_id is not None:
        link = f"{link}&packageOptionId={package_option_id}"
    return link


async def publish_channel_message_created(
    tenant_id: str,
    message: ChannelMessageResponse,
) -> None:
    """Broadcast a new channel message for live drawer updates."""
    await publish_tenant_event(
        tenant_id,
        {
            "type": "internal_channel.message_created",
            "title": "New message in #InternalChannels",
            "body": _message_preview(message.body),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "link": _channel_link(
                lead_id=message.lead_id,
                package_option_id=message.package_option_id,
            ),
            "data": {
                "channel_id": str(message.channel_id),
                "lead_id": str(message.lead_id),
                "workspace_id": (
                    str(message.workspace_id) if message.workspace_id is not None else None
                ),
                "package_option_id": (
                    str(message.package_option_id)
                    if message.package_option_id is not None
                    else None
                ),
                "message": _serialize_message(message),
            },
        },
    )


async def publish_channel_mention(
    tenant_id: str,
    message: ChannelMessageResponse,
    *,
    target_user_id: UUID,
) -> None:
    """Notify a mentioned user that they were pinged in InternalChannels."""
    await publish_tenant_event(
        tenant_id,
        {
            "type": "internal_channel.mention",
            "title": "You were mentioned in #InternalChannels",
            "body": _message_preview(message.body),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "link": _channel_link(
                lead_id=message.lead_id,
                package_option_id=message.package_option_id,
            ),
            "target_user_id": str(target_user_id),
            "data": {
                "channel_id": str(message.channel_id),
                "lead_id": str(message.lead_id),
                "workspace_id": (
                    str(message.workspace_id) if message.workspace_id is not None else None
                ),
                "package_option_id": (
                    str(message.package_option_id)
                    if message.package_option_id is not None
                    else None
                ),
                "message": _serialize_message(message),
            },
        },
    )

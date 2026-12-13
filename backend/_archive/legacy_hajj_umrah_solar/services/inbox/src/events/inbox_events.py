"""Publish realtime Team Inbox events to tenant WebSocket subscribers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from backend.libs.events.tenant_events import publish_tenant_event

InboxUpsertReason = Literal["assigned", "updated", "read"]

# The chat lives on the inbox page, which opens the thread named in the query
# string; the bell's notification click follows the same link.
_INBOX_LINK = "/inbox"


def _conversation_link(conversation_id: Any) -> str:
    """Deep link that opens one thread, or the inbox itself."""
    return f"{_INBOX_LINK}?conversation={conversation_id}" if conversation_id else _INBOX_LINK


def _json_safe(value: Any) -> Any:
    """Convert UUID / datetime values so Redis JSON publish succeeds."""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _assignee_target(conversation: dict[str, Any]) -> Optional[str]:
    assignee = conversation.get("assigned_user_id")
    if assignee is None:
        return None
    text = str(assignee).strip()
    return text or None


async def publish_inbox_conversation_upserted(
    tenant_id: str,
    conversation: dict[str, Any],
    *,
    target_user_id: Optional[str] = None,
    reason: InboxUpsertReason = "updated",
) -> None:
    """Broadcast a conversation list-row change."""
    safe = _json_safe(conversation)
    if not isinstance(safe, dict):
        safe = {"id": conversation.get("id")}
    conv_id = safe.get("id")
    name = (
        safe.get("customer_display_name")
        or safe.get("customer_handle")
        or "Customer"
    )
    if reason == "assigned":
        title = "Chat assigned to you"
        body = f"{name} was assigned to your inbox"
    elif reason == "read":
        title = "Inbox updated"
        body = safe.get("last_message_preview") or "Conversation updated"
    else:
        title = "Inbox updated"
        body = safe.get("last_message_preview") or "Conversation updated"

    await publish_tenant_event(
        tenant_id,
        {
            "type": "inbox.conversation_upserted",
            "title": title,
            "body": body,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "link": _conversation_link(conv_id),
            "target_user_id": target_user_id or _assignee_target(safe),
            "data": {"conversation": safe, "reason": reason},
        },
    )


async def publish_inbox_message_created(
    tenant_id: str,
    *,
    conversation_id: UUID | str,
    message: dict[str, Any],
    target_user_id: Optional[str] = None,
    conversation_name: Optional[str] = None,
) -> None:
    """Broadcast a new inbox message for the open thread.

    ``conversation_name`` is the customer the thread belongs to, which the bell
    prints in its title ("New message from Ayesha"). The notification itself is
    only raised by the frontend for inbound messages the reader is not looking
    at; the event is always published so open threads stay live.
    """
    safe_message = _json_safe(message)
    if not isinstance(safe_message, dict):
        safe_message = {}
    direction = str(safe_message.get("direction") or "").lower()
    customer = " ".join(str(conversation_name or "").split())
    if direction == "inbound":
        title = f"New message from {customer}" if customer else "New inbox message"
    else:
        title = "Message sent"
    preview = " ".join(str(safe_message.get("content") or "").split())
    if len(preview) > 120:
        preview = f"{preview[:119]}…"

    await publish_tenant_event(
        tenant_id,
        {
            "type": "inbox.message_created",
            "title": title,
            "body": preview or title,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "link": _conversation_link(conversation_id),
            "target_user_id": target_user_id,
            "data": {
                "conversation_id": str(conversation_id),
                "message": safe_message,
            },
        },
    )

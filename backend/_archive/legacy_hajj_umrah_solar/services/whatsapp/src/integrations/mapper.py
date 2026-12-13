"""Map a stored WhatsApp inbound message onto a chatbot turn request.

The chatbot engine accepts ``TurnRequest`` only. Gupshup and Cloud API fields
stay in this service.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID


def text_from_provider(payload: dict[str, Any] | None) -> str:
    """Read customer text from a Gupshup or Cloud API body. Empty when absent."""
    if not payload:
        return ""
    if payload.get("object") == "whatsapp_business_account":
        return _cloud_text(payload)
    data = payload.get("payload")
    if isinstance(data, dict):
        kind = str(data.get("type") or "").lower()
        if kind in {"list_reply", "button_reply"}:
            return str(data.get("title") or data.get("id") or "").strip()
        text = data.get("text") or (data.get("body") or {}).get("text")
        if text:
            return str(text).strip()
    direct = payload.get("text")
    return str(direct).strip() if direct else ""


def turn_request_from_provider(
    payload: dict[str, Any] | None,
    *,
    tenant_id: str,
    phone_number: str,
    whatsapp_chat_id: UUID,
    message: str,
    conversation_id: UUID | None = None,
) -> dict[str, Any]:
    """Build the JSON body for ``POST /api/v1/chatbot/turns``.

    ``message`` is the text already stored on ``whatsapp_messages``. The
    provider body is used only when that stored text is blank.
    """
    text = (message or "").strip() or text_from_provider(payload)
    body: dict[str, Any] = {
        "tenant_id": tenant_id,
        "channel": "whatsapp",
        "phone_number": phone_number,
        "whatsapp_chat_id": str(whatsapp_chat_id),
        "message": text,
    }
    if conversation_id is not None:
        body["conversation_id"] = str(conversation_id)
    return body


def _cloud_text(payload: dict[str, Any]) -> str:
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            value = change.get("value") or {}
            for message in value.get("messages") or []:
                if not isinstance(message, dict):
                    continue
                if message.get("type") == "text":
                    return str((message.get("text") or {}).get("body") or "").strip()
                interactive = message.get("interactive") or {}
                reply = (
                    interactive.get("list_reply")
                    or interactive.get("button_reply")
                    or {}
                )
                title = reply.get("title")
                if title:
                    return str(title).strip()
    return ""

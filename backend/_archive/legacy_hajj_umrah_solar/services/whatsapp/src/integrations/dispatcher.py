"""Call one chatbot turn after the inbound WhatsApp row is stored."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Coroutine
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse
from uuid import UUID

import httpx

from backend.libs.common.config import get_config
from backend.libs.common.logging import get_logger
from backend.services.whatsapp.src.integrations.mapper import turn_request_from_provider

logger = get_logger(__name__)

_PENDING: set[asyncio.Task[Any]] = set()
_TEXT = "text"


class TurnTransport(Protocol):
    """POST ``/api/v1/chatbot/turns`` and return the JSON body."""

    async def post_turn(self, body: dict[str, Any]) -> dict[str, Any]:
        """Return the turn response. Raise on transport failure."""


class ReplySender(Protocol):
    """Send one assistant reply through the existing WhatsApp send path."""

    async def send_reply(
        self,
        *,
        tenant_id: str,
        phone_number: str,
        reply: str,
    ) -> None:
        """Store and send the reply once."""


@dataclass(frozen=True)
class InboundTurn:
    """One stored customer message and the flags that decide a bot reply."""

    tenant_id: str
    phone_number: str
    whatsapp_chat_id: UUID
    message: str
    master_enabled: bool
    chat_active: bool
    message_type: str
    provider_payload: dict[str, Any] | None = None


def should_invoke_chatbot(turn: InboundTurn) -> bool:
    """True only when both bot flags are on and the stored text can be a turn."""
    if turn.master_enabled is not True or turn.chat_active is not True:
        return False
    if str(turn.message_type or "").strip().lower() != _TEXT:
        return False
    return bool((turn.message or "").strip())


def schedule_chatbot_turn(work: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
    """Run a turn after the webhook has stored the message.

    The task is not awaited. A slow model call does not hold the provider ack.
    """
    task = asyncio.create_task(work)
    _PENDING.add(task)
    task.add_done_callback(_PENDING.discard)
    return task


class ChatbotTurnDispatcher:
    """Map the stored message, call the engine, and send one reply."""

    def __init__(self, transport: TurnTransport, sender: ReplySender) -> None:
        self._transport = transport
        self._sender = sender

    async def deliver(self, turn: InboundTurn) -> bool:
        """Send one assistant message when the bot is on. Return whether it sent."""
        if not should_invoke_chatbot(turn):
            return False
        body = turn_request_from_provider(
            turn.provider_payload,
            tenant_id=turn.tenant_id,
            phone_number=turn.phone_number,
            whatsapp_chat_id=turn.whatsapp_chat_id,
            message=turn.message,
        )
        data = await self._transport.post_turn(body)
        reply = str(data.get("reply") or "").strip()
        if not reply:
            logger.error(
                "whatsapp.chatbot.empty_reply tenant_id=%s",
                turn.tenant_id,
            )
            return False
        await self._sender.send_reply(
            tenant_id=turn.tenant_id,
            phone_number=turn.phone_number,
            reply=reply,
        )
        return True


class HttpChatbotTransport:
    """Service-token call to the chatbot turn route. This process does not send."""

    async def post_turn(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST the turn body and return the JSON object."""
        base = _resolve_chatbot_base_url()
        if not base:
            logger.error("whatsapp.chatbot.skip chatbot_url empty")
            return {}
        from backend.libs.auth.service_auth import create_service_token

        token = create_service_token(
            caller="whatsapp",
            target="chatbot",
            scopes=["chatbot:invoke"],
        )
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        if _is_loopback_base(base):
            host = _loopback_host_header()
            if host:
                headers["Host"] = host
        url = f"{base}/api/v1/chatbot/turns"
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            logger.error("whatsapp.chatbot.http_error err=%s", type(exc).__name__)
            return {}
        if response.status_code != 200:
            logger.error(
                "whatsapp.chatbot.bad_status status=%s tenant_id=%s",
                response.status_code,
                body.get("tenant_id"),
            )
            return {}
        try:
            data = response.json()
        except ValueError:
            logger.error(
                "whatsapp.chatbot.invalid_json tenant_id=%s", body.get("tenant_id")
            )
            return {}
        return data if isinstance(data, dict) else {}


def _resolve_chatbot_base_url() -> str:
    """Base URL for the chatbot turn call. Gateway loopback stays in-process."""
    service_module = os.getenv("SERVICE_MODULE", "").strip()
    if service_module == "backend.api_gateway.src.main":
        port = os.getenv("PORT", "8080")
        return f"http://127.0.0.1:{port}"
    configured = (get_config().microservice.chatbot_url or "").strip().rstrip("/")
    if configured:
        return configured
    port = os.getenv("PORT", "8080")
    return f"http://127.0.0.1:{port}"


def _is_loopback_base(base: str) -> bool:
    normalized = (base or "").strip().lower()
    return normalized.startswith("http://127.0.0.1") or normalized.startswith(
        "http://localhost"
    )


def _loopback_host_header() -> str | None:
    """Trusted Host value for in-process gateway loopback."""
    cfg = get_config()
    raw = (cfg.microservice.public_gateway_base_url or "").strip() or (
        cfg.microservice.api_gateway_url or ""
    ).strip()
    if not raw:
        return None
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    return parsed.hostname

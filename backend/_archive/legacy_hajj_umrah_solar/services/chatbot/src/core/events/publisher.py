"""Publish section 45 events in-process and through the shared event bus."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from backend.libs.common.logging import get_logger
from backend.services.chatbot.src.core.events.models import ChatbotEvent

logger = get_logger(__name__)

CHANNEL = "chatbot"
EventTransport = Callable[[str, dict[str, Any]], Awaitable[None]]


class EventPublisher:
    """Keep one in-process copy and deliver the same payload to the bus.

    Names and payload keys stay stable so a queue can replace Redis later.
    """

    def __init__(
        self,
        transport: EventTransport | None = None,
        *,
        remote: bool = True,
    ) -> None:
        self._transport = transport
        self._remote = remote
        self.delivered: list[dict[str, Any]] = []

    async def publish(self, name: ChatbotEvent | str, payload: dict[str, Any]) -> None:
        """Record the event, then hand it to the shared publisher."""
        event = {
            "name": str(name.value if isinstance(name, ChatbotEvent) else name),
            "payload": dict(payload),
        }
        self.delivered.append(event)
        transport = self._transport
        if transport is None and self._remote:
            transport = _remote_publish
        if transport is None:
            return
        try:
            await transport(CHANNEL, event)
        except Exception:
            logger.warning("chatbot.event.publish_failed name=%s", event["name"])


async def _remote_publish(channel: str, message: dict[str, Any]) -> None:
    """Deliver through ``backend.libs.events``. A missing bus does not fail the turn."""
    from backend.libs.events.producer import publish_event

    await asyncio.wait_for(publish_event(channel, message), timeout=0.3)

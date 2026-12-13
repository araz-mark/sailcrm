"""Run an allowed tool and store the call."""

from __future__ import annotations

import inspect
import time
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from backend.services.chatbot.src.base.exceptions import ToolNotAllowedError
from backend.services.chatbot.src.core.conversation.repository import (
    ConversationRepository,
)
from backend.services.chatbot.src.core.events.models import PACKAGE_TOOLS, ChatbotEvent
from backend.services.chatbot.src.core.events.publisher import EventPublisher
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.tools.registry import ToolRegistry
from backend.services.chatbot.src.domain.models import ChatbotToolExecution


class ToolExecutor:
    """Check the allow-list, validate input, call the tool, and persist the row."""

    def __init__(
        self,
        registry: ToolRegistry,
        memory: MemoryService,
        conversations: ConversationRepository,
        events: EventPublisher | None = None,
    ) -> None:
        self._registry = registry
        self._memory = memory
        self._conversations = conversations
        self._events = events

    async def execute(
        self,
        tool_name: str,
        *,
        allowed_tools: tuple[str, ...] | list[str],
        payload: dict[str, Any],
        whatsapp_message_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Return the tool's structured result. An unknown name is not allowed."""
        if tool_name not in allowed_tools:
            raise ToolNotAllowedError(tool_name, tenant_id=payload.get("tenant_id"))
        definition = self._registry.get(tool_name)
        if definition is None:
            raise ToolNotAllowedError(tool_name, tenant_id=payload.get("tenant_id"))
        await self._publish(ChatbotEvent.TOOL_EXECUTION_STARTED, tool_name, payload)
        try:
            validated = definition.input_model.model_validate(payload)
        except ValidationError:
            failed = {
                "success": False,
                "tool": tool_name,
                "data": {"error_code": "invalid_tool_input"},
            }
            stored = await self._store(
                tool_name=tool_name,
                payload=payload,
                result=failed,
                whatsapp_message_id=whatsapp_message_id,
            )
            await self._publish_finished(tool_name, payload, stored)
            return stored
        missing = list(getattr(validated, "missing_fields", []) or [])
        if definition.requires_complete and missing:
            raise ToolNotAllowedError(
                tool_name,
                tenant_id=getattr(validated, "tenant_id", None),
            )
        if tool_name in PACKAGE_TOOLS:
            await self._publish(
                ChatbotEvent.PACKAGE_CALCULATION_REQUESTED,
                tool_name,
                payload,
            )
        started = time.perf_counter()
        try:
            outcome = definition.handler(validated)
            if inspect.isawaitable(outcome):
                outcome = await outcome
            result = dict(outcome)
        except Exception:
            result = {
                "success": False,
                "tool": tool_name,
                "data": {"error_code": "tool_failed"},
            }
        result.setdefault("tool", tool_name)
        result.setdefault("success", False)
        stored = await self._store(
            tool_name=tool_name,
            payload=validated.model_dump(mode="json"),
            result=result,
            whatsapp_message_id=whatsapp_message_id,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        await self._publish_finished(tool_name, payload, stored)
        return stored

    async def _store(
        self,
        *,
        tool_name: str,
        payload: dict[str, Any],
        result: dict[str, Any],
        whatsapp_message_id: UUID | None,
        latency_ms: int | None = None,
    ) -> dict[str, Any]:
        """Persist the call and the lead id when the tool returned one."""
        tenant_id = str(payload.get("tenant_id") or "")
        conversation_raw = payload.get("conversation_id")
        conversation_id = (
            UUID(str(conversation_raw)) if conversation_raw is not None else None
        )
        if tenant_id and conversation_id is not None:
            await self._memory.add_tool_execution(
                ChatbotToolExecution(
                    tenant_id=tenant_id,
                    conversation_id=conversation_id,
                    whatsapp_message_id=whatsapp_message_id,
                    tool_name=tool_name,
                    input=payload,
                    result=result,
                    success=bool(result.get("success")),
                    latency_ms=latency_ms,
                )
            )
        lead_raw = (result.get("data") or {}).get("lead_id")
        if lead_raw and tenant_id and conversation_id is not None:
            await self._conversations.set_lead_id(
                tenant_id,
                conversation_id,
                UUID(str(lead_raw)),
            )
        return result

    async def _publish(
        self,
        name: ChatbotEvent,
        tool_name: str,
        payload: dict[str, Any],
        *,
        success: bool | None = None,
        lead_id: str | None = None,
    ) -> None:
        """Emit a tool event. Phone numbers and field values stay out of the payload."""
        if self._events is None:
            return
        conversation_raw = payload.get("conversation_id")
        body: dict[str, Any] = {
            "tenant_id": payload.get("tenant_id"),
            "conversation_id": (
                str(conversation_raw) if conversation_raw is not None else None
            ),
            "tool": tool_name,
        }
        if success is not None:
            body["success"] = success
        if lead_id is not None:
            body["lead_id"] = lead_id
        await self._events.publish(name, body)

    async def _publish_finished(
        self,
        tool_name: str,
        payload: dict[str, Any],
        result: dict[str, Any],
    ) -> None:
        """Record completion, package calculation, and a new lead."""
        success = bool(result.get("success"))
        await self._publish(
            ChatbotEvent.TOOL_EXECUTION_COMPLETED,
            tool_name,
            payload,
            success=success,
        )
        if tool_name in PACKAGE_TOOLS:
            await self._publish(
                ChatbotEvent.PACKAGE_CALCULATED,
                tool_name,
                payload,
                success=success,
            )
        data = result.get("data") if isinstance(result.get("data"), dict) else {}
        lead_raw = data.get("lead_id")
        if success and lead_raw and not payload.get("lead_id"):
            await self._publish(
                ChatbotEvent.LEAD_CREATED,
                tool_name,
                payload,
                lead_id=str(lead_raw),
            )
        if success and data.get("assigned_user") is not None and lead_raw:
            await self._publish(
                ChatbotEvent.LEAD_ASSIGNED,
                tool_name,
                payload,
                lead_id=str(lead_raw),
            )

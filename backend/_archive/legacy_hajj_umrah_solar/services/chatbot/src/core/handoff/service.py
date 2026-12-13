"""Stop the bot, store a salesperson summary, and create a lead when needed."""

from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.libs.common.logging import get_logger
from backend.services.chatbot.src.base.exceptions import ConversationNotFoundError
from backend.services.chatbot.src.core.conversation.repository import (
    ConversationRepository,
)
from backend.services.chatbot.src.core.events.models import ChatbotEvent
from backend.services.chatbot.src.core.events.publisher import EventPublisher
from backend.services.chatbot.src.core.handoff.models import (
    HandoffCause,
    HandoffOutcome,
    salesperson_summary,
    status_for,
)
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.domain.enums import (
    ConversationStatus,
    PricingContext,
    WorkflowAction,
    WorkflowStatus,
)
from backend.services.chatbot.src.integrations.crm.client import CrmClient
from backend.services.chatbot.src.tools.crm._result import crm_failure
from backend.services.chatbot.src.tools.crm.assign_lead import assign_lead
from backend.services.chatbot.src.tools.crm.create_lead import create_lead

logger = get_logger(__name__)


class ChatFlagStore(Protocol):
    """Writes ``whatsapp_chats.is_chatbot_active`` for one tenant chat."""

    async def set_active(
        self,
        tenant_id: str,
        whatsapp_chat_id: UUID,
        active: bool,
    ) -> None:
        """Turn the per-chat bot on or off."""


class LeadWriter(Protocol):
    """Creates and assigns a lead when this conversation does not have one."""

    async def ensure_lead(
        self,
        payload: ToolCallInput,
    ) -> tuple[UUID | None, list[dict[str, Any]]]:
        """Return the lead id and the CRM tool results. An existing id is kept."""


class SessionChatFlags:
    """Update the WhatsApp chat flag in the current transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def set_active(
        self,
        tenant_id: str,
        whatsapp_chat_id: UUID,
        active: bool,
    ) -> None:
        """Set ``is_chatbot_active`` for this tenant and chat."""
        await self._session.execute(
            text(
                """
                UPDATE whatsapp_chats
                SET is_chatbot_active = :active, updated_at = NOW()
                WHERE tenant_id = :tenant_id AND id = :chat_id
                """
            ),
            {
                "active": active,
                "tenant_id": tenant_id,
                "chat_id": whatsapp_chat_id,
            },
        )


class CrmLeadWriter:
    """Create then assign through the existing CRM tools."""

    def __init__(self, client: CrmClient | None = None) -> None:
        self._client = client or CrmClient()

    async def ensure_lead(
        self,
        payload: ToolCallInput,
    ) -> tuple[UUID | None, list[dict[str, Any]]]:
        """Skip the write when a lead id is already stored or the type is unknown."""
        if payload.lead_id is not None:
            return payload.lead_id, []
        if not payload.lead_type:
            return None, []
        try:
            created = await create_lead(payload, client=self._client)
        except Exception:
            logger.exception(
                "chatbot.handoff.lead_failed tenant_id=%s",
                payload.tenant_id,
            )
            return None, [crm_failure("create_lead", "crm_unavailable")]
        if not created.get("success"):
            return None, [created]
        lead_id = UUID(str(created["data"]["lead_id"]))
        try:
            assigned = await assign_lead(
                payload.model_copy(update={"lead_id": lead_id}),
                client=self._client,
            )
        except Exception:
            logger.exception(
                "chatbot.handoff.assign_failed tenant_id=%s",
                payload.tenant_id,
            )
            return lead_id, [
                created,
                crm_failure("assign_lead", "crm_unavailable", lead_id),
            ]
        return lead_id, [created, assigned]


class HandoffService:
    """Move a conversation to staff and keep the qualification that was collected."""

    def __init__(
        self,
        conversations: ConversationRepository,
        memory: MemoryService,
        flags: ChatFlagStore,
        leads: LeadWriter,
        events: EventPublisher | None = None,
    ) -> None:
        self._conversations = conversations
        self._memory = memory
        self._flags = flags
        self._leads = leads
        self._events = events

    async def apply(
        self,
        *,
        tenant_id: str,
        conversation_id: UUID,
        cause: HandoffCause,
        intent: str | None = None,
        tool_result: dict[str, Any] | None = None,
        pricing_context: str = PricingContext.CLIENT.value,
    ) -> HandoffOutcome:
        """Stop the bot, store the summary, and create a lead when none exists."""
        conversation = await self._conversations.get_by_id(tenant_id, conversation_id)
        if conversation is None:
            raise ConversationNotFoundError(str(conversation_id), tenant_id=tenant_id)
        qualification = await self._memory.get_qualification(tenant_id, conversation_id)
        if qualification is None:
            raise ConversationNotFoundError(str(conversation_id), tenant_id=tenant_id)
        status = status_for(cause)
        previous_lead = conversation.lead_id
        conversation.status = status
        await self._flags.set_active(tenant_id, conversation.whatsapp_chat_id, False)
        await self._mark_workflow(tenant_id, conversation_id, cause)
        filled = dict(qualification.fields or {})
        missing = list(qualification.missing_fields or [])
        existing_row = await self._memory.get_summary(tenant_id, conversation_id)
        existing = dict(existing_row.summary) if existing_row is not None else {}
        tool_results = await self._tool_results(tenant_id, conversation_id, tool_result)
        summary = salesperson_summary(
            phone_number=conversation.phone_number,
            lead_type=qualification.lead_type,
            sub_type=qualification.sub_type,
            filled_fields=filled,
            missing_fields=missing,
            tool_results=tool_results,
            intent=intent,
            existing=existing,
        )
        context = list(summary.get("important_context") or [])
        context.append(cause.value)
        summary["important_context"] = context
        lead_id, crm_results = await self._leads.ensure_lead(
            ToolCallInput(
                tenant_id=tenant_id,
                pricing_context=pricing_context or conversation.pricing_context,
                qualification=filled,
                conversation_id=conversation_id,
                phone_number=conversation.phone_number,
                lead_id=conversation.lead_id,
                lead_type=qualification.lead_type,
                sub_type=qualification.sub_type,
                summary=summary,
                missing_fields=[str(name) for name in missing],
            )
        )
        if crm_results:
            summary["tool_results"] = list(summary["tool_results"]) + crm_results
        if lead_id is not None:
            conversation.lead_id = lead_id
        await self._memory.save_summary(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            summary=summary,
        )
        await self._conversations.flush()
        await self._publish_handoff(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            cause=cause,
            status=status,
            previous_lead=previous_lead,
            lead_id=conversation.lead_id,
            crm_results=crm_results,
        )
        logger.info(
            "chatbot.handoff tenant_id=%s conversation_id=%s status=%s cause=%s",
            tenant_id,
            conversation_id,
            status,
            cause.value,
        )
        return HandoffOutcome(
            status=status,
            lead_id=conversation.lead_id,
            summary=summary,
            chatbot_active=False,
        )

    async def _publish_handoff(
        self,
        *,
        tenant_id: str,
        conversation_id: UUID,
        cause: HandoffCause,
        status: str,
        previous_lead: UUID | None,
        lead_id: UUID | None,
        crm_results: list[dict[str, Any]],
    ) -> None:
        """Emit handoff events. The summary phone number is not copied onto the bus."""
        if self._events is None:
            return
        body = {
            "tenant_id": tenant_id,
            "conversation_id": str(conversation_id),
            "status": status,
        }
        if cause is HandoffCause.QUALIFICATION_COMPLETE:
            await self._events.publish(ChatbotEvent.CONVERSATION_COMPLETED, body)
        else:
            await self._events.publish(ChatbotEvent.HUMAN_HANDOFF_REQUESTED, body)
        if previous_lead is None and lead_id is not None:
            await self._events.publish(
                ChatbotEvent.LEAD_CREATED,
                {**body, "lead_id": str(lead_id)},
            )
        assigned = any(
            item.get("tool") == "assign_lead" and item.get("success")
            for item in crm_results
        )
        if assigned and lead_id is not None:
            await self._events.publish(
                ChatbotEvent.LEAD_ASSIGNED,
                {**body, "lead_id": str(lead_id)},
            )

    async def resume(self, tenant_id: str, conversation_id: UUID) -> HandoffOutcome:
        """Turn the bot back on and keep the qualification already stored."""
        conversation = await self._conversations.get_by_id(tenant_id, conversation_id)
        if conversation is None:
            raise ConversationNotFoundError(str(conversation_id), tenant_id=tenant_id)
        qualification = await self._memory.get_qualification(tenant_id, conversation_id)
        if qualification is None:
            raise ConversationNotFoundError(str(conversation_id), tenant_id=tenant_id)
        conversation.status = ConversationStatus.ACTIVE.value
        await self._flags.set_active(tenant_id, conversation.whatsapp_chat_id, True)
        workflow = await self._memory.get_workflow(tenant_id, conversation_id)
        if workflow is not None and workflow.status == WorkflowStatus.PAUSED.value:
            workflow.status = WorkflowStatus.RUNNING.value
            workflow.pause_reason = None
        await self._memory.flush()
        await self._conversations.flush()
        existing = await self._memory.get_summary(tenant_id, conversation_id)
        summary = dict(existing.summary) if existing is not None else {}
        return HandoffOutcome(
            status=conversation.status,
            lead_id=conversation.lead_id,
            summary=summary,
            chatbot_active=True,
        )

    async def _mark_workflow(
        self,
        tenant_id: str,
        conversation_id: UUID,
        cause: HandoffCause,
    ) -> None:
        workflow = await self._memory.get_workflow(tenant_id, conversation_id)
        if workflow is None:
            return
        if cause is HandoffCause.QUALIFICATION_COMPLETE:
            workflow.status = WorkflowStatus.COMPLETED.value
            workflow.pause_reason = None
            workflow.last_action = WorkflowAction.COMPLETE.value
            return
        workflow.status = WorkflowStatus.PAUSED.value
        workflow.pause_reason = (
            "request_human" if cause is HandoffCause.REQUEST_HUMAN else cause.value
        )
        workflow.last_action = WorkflowAction.HANDOFF.value

    async def _tool_results(
        self,
        tenant_id: str,
        conversation_id: UUID,
        tool_result: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        executions = await self._memory.list_tool_executions(tenant_id, conversation_id)
        stored = [
            {
                "tool": item.tool_name,
                "success": item.success,
                "result": item.result,
            }
            for item in reversed(executions)
        ]
        if tool_result and (not stored or stored[-1]["result"] != tool_result):
            stored.append(
                {
                    "tool": tool_result.get("tool"),
                    "success": bool(tool_result.get("success")),
                    "result": tool_result,
                }
            )
        return stored

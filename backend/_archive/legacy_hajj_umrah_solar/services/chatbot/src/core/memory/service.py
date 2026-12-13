"""Load the separate memory pieces for one conversation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from backend.libs.contracts.models.whatsAppMessage import WhatsAppMessage
from backend.services.chatbot.src.core.memory.repository import MemoryRepository
from backend.services.chatbot.src.domain.enums import WorkflowStatus
from backend.services.chatbot.src.domain.models import (
    ChatbotConversation,
    ChatbotFieldAudit,
    ChatbotQualification,
    ChatbotSummary,
    ChatbotToolExecution,
    ChatbotWorkflowExecution,
)


@dataclass
class ConversationMemory:
    """History, inquiry, workflow, tools, and summary kept apart."""

    qualification: ChatbotQualification | None
    workflow: ChatbotWorkflowExecution | None
    summary: ChatbotSummary | None
    recent_messages: list[WhatsAppMessage] = field(default_factory=list)
    latest_tool: ChatbotToolExecution | None = None
    preferences: dict[str, Any] = field(default_factory=dict)


class MemoryService:
    """Read engine memory for one tenant. Qualification holds only the inquiry."""

    def __init__(self, repository: MemoryRepository) -> None:
        self._repository = repository

    async def load(
        self,
        tenant_id: str,
        conversation_id: UUID,
        whatsapp_chat_id: UUID,
    ) -> ConversationMemory:
        """Load each memory piece with the tenant filter."""
        qualification = await self._repository.get_qualification(
            tenant_id, conversation_id
        )
        workflow = await self._repository.get_workflow(tenant_id, conversation_id)
        summary = await self._repository.get_summary(tenant_id, conversation_id)
        messages = await self._repository.list_recent_messages(
            tenant_id, whatsapp_chat_id
        )
        tools = await self._repository.list_tool_executions(tenant_id, conversation_id)
        return ConversationMemory(
            qualification=qualification,
            workflow=workflow,
            summary=summary,
            recent_messages=messages,
            latest_tool=tools[0] if tools else None,
            preferences={},
        )

    async def ensure_qualification(
        self,
        conversation: ChatbotConversation,
    ) -> ChatbotQualification:
        """Return the inquiry row, creating an empty one when this chat is new."""
        existing = await self._repository.get_qualification(
            conversation.tenant_id,
            conversation.id,
        )
        if existing is not None:
            return existing
        created = ChatbotQualification(
            tenant_id=conversation.tenant_id,
            conversation_id=conversation.id,
            fields={},
            missing_fields=[],
            status="qualifying",
        )
        return await self._repository.add_qualification(created)

    async def reset_qualification(
        self, conversation: ChatbotConversation
    ) -> ChatbotQualification:
        """Clear the inquiry on the same conversation after a closed chat reopens."""
        qualification = await self.ensure_qualification(conversation)
        qualification.lead_type = None
        qualification.sub_type = None
        qualification.fields = {}
        qualification.missing_fields = []
        qualification.status = "qualifying"
        await self._repository.flush()
        return qualification

    async def add_field_audit(self, audit: ChatbotFieldAudit) -> ChatbotFieldAudit:
        """Persist one accepted qualification change for this tenant."""
        return await self._repository.add_field_audit(audit)

    async def flush(self) -> None:
        """Flush pending qualification updates in the current transaction."""
        await self._repository.flush()

    async def add_tool_execution(
        self,
        execution: ChatbotToolExecution,
    ) -> ChatbotToolExecution:
        """Persist one tool call for this tenant."""
        return await self._repository.add_tool_execution(execution)

    async def list_tool_executions(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> list[ChatbotToolExecution]:
        """Return tool calls for this conversation, newest first."""
        return await self._repository.list_tool_executions(tenant_id, conversation_id)

    async def get_qualification(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotQualification | None:
        """Return the current inquiry for this tenant and conversation."""
        return await self._repository.get_qualification(tenant_id, conversation_id)

    async def get_workflow(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotWorkflowExecution | None:
        """Return the current workflow row for this tenant."""
        return await self._repository.get_workflow(tenant_id, conversation_id)

    async def ensure_workflow(
        self,
        *,
        tenant_id: str,
        conversation_id: UUID,
        workflow_id: str,
    ) -> ChatbotWorkflowExecution:
        """Return the workflow row, creating it or pointing it at ``workflow_id``."""
        existing = await self._repository.get_workflow(tenant_id, conversation_id)
        if existing is None:
            created = ChatbotWorkflowExecution(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                workflow_id=workflow_id,
                status=WorkflowStatus.RUNNING.value,
            )
            return await self._repository.add_workflow(created)
        if existing.workflow_id != workflow_id:
            existing.workflow_id = workflow_id
            existing.status = WorkflowStatus.RUNNING.value
            existing.pause_reason = None
            existing.last_action = None
            await self._repository.flush()
        return existing

    async def get_summary(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotSummary | None:
        """Return the running summary for this tenant."""
        return await self._repository.get_summary(tenant_id, conversation_id)

    async def save_summary(
        self,
        *,
        tenant_id: str,
        conversation_id: UUID,
        summary: dict[str, Any],
    ) -> ChatbotSummary:
        """Insert or replace the structured summary for this conversation."""
        existing = await self._repository.get_summary(tenant_id, conversation_id)
        if existing is None:
            created = ChatbotSummary(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                summary=summary,
            )
            return await self._repository.add_summary(created)
        existing.summary = summary
        await self._repository.flush()
        return existing

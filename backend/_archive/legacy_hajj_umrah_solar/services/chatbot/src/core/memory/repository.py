"""Tenant-scoped qualification memory and WhatsApp transcript reads."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.libs.contracts.models.whatsAppMessage import WhatsAppMessage
from backend.services.chatbot.src.domain.models import (
    ChatbotFieldAudit,
    ChatbotQualification,
    ChatbotSummary,
    ChatbotToolExecution,
    ChatbotWorkflowExecution,
)


class MemoryRepository:
    """Read engine state and the existing WhatsApp transcript for one tenant."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_recent_messages(
        self,
        tenant_id: str,
        chat_id: UUID,
        *,
        limit: int = 30,
    ) -> list[WhatsAppMessage]:
        """Return recent WhatsApp messages for one chat, newest first.

        Uses ``ix_whatsapp_messages_tenant_chat_created``. Does not copy rows
        into a chatbot message table.
        """
        stmt = (
            select(WhatsAppMessage)
            .where(
                WhatsAppMessage.tenant_id == tenant_id,
                WhatsAppMessage.chat_id == chat_id,
            )
            .order_by(WhatsAppMessage.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_qualification(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotQualification | None:
        """Return the current inquiry for a conversation in this tenant."""
        stmt = select(ChatbotQualification).where(
            ChatbotQualification.tenant_id == tenant_id,
            ChatbotQualification.conversation_id == conversation_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def add_qualification(
        self,
        qualification: ChatbotQualification,
    ) -> ChatbotQualification:
        """Insert the current inquiry. The caller owns the transaction."""
        self._session.add(qualification)
        await self._session.flush()
        return qualification

    async def flush(self) -> None:
        """Write pending qualification updates in the current transaction."""
        await self._session.flush()

    async def get_workflow(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotWorkflowExecution | None:
        """Return the current workflow execution for this tenant."""
        stmt = select(ChatbotWorkflowExecution).where(
            ChatbotWorkflowExecution.tenant_id == tenant_id,
            ChatbotWorkflowExecution.conversation_id == conversation_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def add_workflow(
        self,
        workflow: ChatbotWorkflowExecution,
    ) -> ChatbotWorkflowExecution:
        """Insert the current workflow row. The caller owns the transaction."""
        self._session.add(workflow)
        await self._session.flush()
        return workflow

    async def get_summary(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotSummary | None:
        """Return the running summary for this tenant."""
        stmt = select(ChatbotSummary).where(
            ChatbotSummary.tenant_id == tenant_id,
            ChatbotSummary.conversation_id == conversation_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def add_summary(self, summary: ChatbotSummary) -> ChatbotSummary:
        """Insert the running summary. The caller owns the transaction."""
        self._session.add(summary)
        await self._session.flush()
        return summary

    async def list_field_audit(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> list[ChatbotFieldAudit]:
        """Return field corrections for one conversation, newest first."""
        stmt = (
            select(ChatbotFieldAudit)
            .where(
                ChatbotFieldAudit.tenant_id == tenant_id,
                ChatbotFieldAudit.conversation_id == conversation_id,
            )
            .order_by(ChatbotFieldAudit.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def add_field_audit(self, audit: ChatbotFieldAudit) -> ChatbotFieldAudit:
        """Insert one accepted field change. The caller owns the transaction."""
        self._session.add(audit)
        await self._session.flush()
        return audit

    async def list_tool_executions(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> list[ChatbotToolExecution]:
        """Return tool calls for one conversation, newest first."""
        stmt = (
            select(ChatbotToolExecution)
            .where(
                ChatbotToolExecution.tenant_id == tenant_id,
                ChatbotToolExecution.conversation_id == conversation_id,
            )
            .order_by(ChatbotToolExecution.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def add_tool_execution(
        self,
        execution: ChatbotToolExecution,
    ) -> ChatbotToolExecution:
        """Insert one tool call. The caller owns the transaction."""
        self._session.add(execution)
        await self._session.flush()
        return execution

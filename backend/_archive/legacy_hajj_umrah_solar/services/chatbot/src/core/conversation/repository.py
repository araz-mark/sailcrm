"""Tenant-scoped access to chatbot conversations."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.services.chatbot.src.base.exceptions import ConversationNotFoundError
from backend.services.chatbot.src.domain.models import ChatbotConversation


class ConversationRepository:
    """Load and insert engine conversations. Every query filters by tenant."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotConversation | None:
        """Return the conversation when it belongs to the tenant."""
        stmt = select(ChatbotConversation).where(
            ChatbotConversation.tenant_id == tenant_id,
            ChatbotConversation.id == conversation_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_whatsapp_chat(
        self,
        tenant_id: str,
        whatsapp_chat_id: UUID,
    ) -> ChatbotConversation | None:
        """Return the engine row linked to one WhatsApp chat."""
        stmt = select(ChatbotConversation).where(
            ChatbotConversation.tenant_id == tenant_id,
            ChatbotConversation.whatsapp_chat_id == whatsapp_chat_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_phone(
        self,
        tenant_id: str,
        phone_number: str,
    ) -> ChatbotConversation | None:
        """Return the newest engine row for this tenant and phone."""
        stmt = (
            select(ChatbotConversation)
            .where(
                ChatbotConversation.tenant_id == tenant_id,
                ChatbotConversation.phone_number == phone_number,
            )
            .order_by(ChatbotConversation.updated_at.desc())
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def add(self, conversation: ChatbotConversation) -> ChatbotConversation:
        """Insert a conversation. The caller owns the outer transaction.

        The insert runs in a savepoint. A duplicate WhatsApp chat raises
        ``IntegrityError`` and leaves the request transaction usable, so the
        caller can load the row that already exists.
        """
        async with self._session.begin_nested():
            self._session.add(conversation)
            await self._session.flush()
        return conversation

    async def flush(self) -> None:
        """Write pending conversation updates in the current transaction."""
        await self._session.flush()

    async def set_lead_id(
        self,
        tenant_id: str,
        conversation_id: UUID,
        lead_id: UUID,
    ) -> ChatbotConversation:
        """Store the leads-service id on this tenant's conversation."""
        conversation = await self.get_by_id(tenant_id, conversation_id)
        if conversation is None:
            raise ConversationNotFoundError(str(conversation_id), tenant_id=tenant_id)
        conversation.lead_id = lead_id
        await self.flush()
        return conversation

    async def set_language(
        self,
        tenant_id: str,
        conversation_id: UUID,
        language: str,
    ) -> ChatbotConversation:
        """Store the customer language until a later turn detects a switch."""
        conversation = await self.get_by_id(tenant_id, conversation_id)
        if conversation is None:
            raise ConversationNotFoundError(str(conversation_id), tenant_id=tenant_id)
        conversation.language = language
        await self.flush()
        return conversation

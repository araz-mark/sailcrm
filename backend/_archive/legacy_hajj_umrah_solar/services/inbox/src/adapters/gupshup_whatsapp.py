"""
WhatsApp adapter for Team Inbox outbound sends.

v1 reuses ``WhatsAppService.send_message`` (Gupshup + ``whatsapp_messages``
+ dual-write into ``inbox_*``). This module is a thin façade for the inbox
channel router so Messenger/Instagram adapters can mirror the same shape later.
"""

from __future__ import annotations

from typing import Any, Optional
from uuid import UUID

from backend.libs.contracts.models.whatsAppMessage import (
    MessageType,
    SenderType,
    WhatsAppMessage,
)
from backend.services.whatsapp.src.services.whatsapp_service import WhatsAppService


class GupshupWhatsAppInboxAdapter:
    """Send WhatsApp messages via the existing WhatsApp microservice logic."""

    def __init__(self, whatsapp_service: Optional[WhatsAppService] = None) -> None:
        self._wa = whatsapp_service or WhatsAppService()

    async def send_text(
        self,
        *,
        tenant_id: str,
        customer_phone: str,
        content: str,
        lead_id: Optional[UUID],
        sender_id: UUID,
        media_url: Optional[str] = None,
        filename: Optional[str] = None,
        caption: Optional[str] = None,
        message_type: MessageType = MessageType.TEXT,
    ) -> WhatsAppMessage:
        """Outbound agent message (persists WA + inbox via dual-write)."""
        return await self._wa.send_message(
            tenant_id=tenant_id,
            customer_phone=customer_phone,
            content=content,
            lead_id=lead_id,
            sender_type=SenderType.AGENT,
            sender_id=sender_id,
            message_type=message_type,
            media_url=media_url,
            filename=filename,
            caption=caption,
        )


def get_gupshup_whatsapp_adapter() -> GupshupWhatsAppInboxAdapter:
    """Return a default WhatsApp inbox adapter instance."""
    return GupshupWhatsAppInboxAdapter()

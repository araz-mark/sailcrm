"""Typed failures for the chatbot test harness."""

from __future__ import annotations

from typing import Any, Optional
from uuid import UUID

from backend.libs.common.exceptions import ErrorCode, HUPlatformException


class ChatbotTestingError(HUPlatformException):
    """Base error for a failed test turn."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        error_code: Optional[ErrorCode] = None,
        details: Optional[dict[str, Any]] = None,
        tenant_id: Optional[str] = None,
    ) -> None:
        self.status_code = status_code
        super().__init__(
            message,
            error_code=error_code or ErrorCode.EXTERNAL_SERVICE_ERROR,
            details=details,
            tenant_id=tenant_id,
        )


class ChatIdentityConflict(ChatbotTestingError):
    """The supplied phone and WhatsApp chat id do not match one chat."""

    def __init__(self, message: str, *, whatsapp_chat_id: UUID) -> None:
        super().__init__(
            message,
            status_code=409,
            error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            details={"whatsapp_chat_id": str(whatsapp_chat_id)},
        )

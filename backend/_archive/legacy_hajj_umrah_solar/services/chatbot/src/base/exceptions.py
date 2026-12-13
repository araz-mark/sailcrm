"""Domain exceptions for the chatbot service."""

from __future__ import annotations

from typing import Any, Optional

from backend.libs.common.exceptions import ErrorCode, HUPlatformException


class ChatbotError(HUPlatformException):
    """Base exception for chatbot domain errors."""

    def __init__(
        self,
        message: str,
        *,
        error_code: Optional[ErrorCode] = None,
        details: Optional[dict[str, Any]] = None,
        tenant_id: Optional[str] = None,
    ) -> None:
        super().__init__(
            message,
            error_code=error_code or ErrorCode.BUSINESS_RULE_VIOLATION,
            details=details,
            tenant_id=tenant_id,
        )


class ConversationNotFoundError(ChatbotError):
    """Raised when a conversation does not exist for the tenant."""

    def __init__(
        self,
        conversation_id: str,
        *,
        tenant_id: Optional[str] = None,
    ) -> None:
        super().__init__(
            f"Conversation '{conversation_id}' was not found",
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            details={"conversation_id": conversation_id},
            tenant_id=tenant_id,
        )


class TenantMismatchError(ChatbotError):
    """Raised when a record does not belong to the caller's tenant."""

    def __init__(
        self,
        message: str = "Tenant isolation violation",
        *,
        tenant_id: Optional[str] = None,
    ) -> None:
        super().__init__(
            message,
            error_code=ErrorCode.TENANT_ISOLATION_VIOLATION,
            tenant_id=tenant_id,
        )


class ExtractionError(ChatbotError):
    """Raised when structured extraction cannot be applied."""

    def __init__(
        self,
        message: str = "Structured extraction failed",
        *,
        tenant_id: Optional[str] = None,
    ) -> None:
        super().__init__(
            message,
            error_code=ErrorCode.VALIDATION_ERROR,
            tenant_id=tenant_id,
        )


class ValidationRejected(ChatbotError):
    """Raised when a deterministic check rejects an extracted value."""

    def __init__(
        self,
        message: str,
        *,
        field: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> None:
        details: dict[str, Any] = {}
        if field is not None:
            details["field"] = field
        super().__init__(
            message,
            error_code=ErrorCode.INVALID_VALUE,
            details=details,
            tenant_id=tenant_id,
        )


class ToolNotAllowedError(ChatbotError):
    """Raised when a workflow does not allow the requested tool."""

    def __init__(
        self,
        tool_name: str,
        *,
        tenant_id: Optional[str] = None,
    ) -> None:
        super().__init__(
            f"Tool '{tool_name}' is not allowed",
            error_code=ErrorCode.OPERATION_NOT_ALLOWED,
            details={"tool": tool_name},
            tenant_id=tenant_id,
        )


class ToolExecutionError(ChatbotError):
    """Raised when an allowed tool fails while calling a backend service."""

    def __init__(
        self,
        tool_name: str,
        message: str = "Tool execution failed",
        *,
        tenant_id: Optional[str] = None,
    ) -> None:
        super().__init__(
            message,
            error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
            details={"tool": tool_name},
            tenant_id=tenant_id,
        )


class LlmOutputError(ChatbotError):
    """Raised when the model response is not valid structured output."""

    def __init__(
        self,
        message: str = "Model output was not valid structured JSON",
        *,
        tenant_id: Optional[str] = None,
    ) -> None:
        super().__init__(
            message,
            error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
            tenant_id=tenant_id,
        )

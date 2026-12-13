"""Request-scoped chatbot testing service."""

from __future__ import annotations

from backend.libs.common.config import get_config
from backend.services.chatbot_testing.src.services.testing_service import (
    ChatbotTestingService,
)


def get_testing_service() -> ChatbotTestingService:
    """Build a client for the configured chatbot service."""
    return ChatbotTestingService(get_config().microservice.chatbot_url)

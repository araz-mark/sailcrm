"""Prepare the active-workflow slice and extract structured fields."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.context.models import (
    ConversationContext,
    TranscriptMessage,
)
from backend.services.chatbot.src.core.extraction.extractor import Extractor
from backend.services.chatbot.src.core.extraction.models import ExtractionResult


class ExtractionService:
    """Extract from the workflow id, known fields, missing fields, and a short transcript."""

    def __init__(self, extractor: Extractor) -> None:
        self._extractor = extractor

    async def extract(
        self,
        *,
        workflow_id: str | None,
        known_fields: dict[str, Any],
        missing_fields: list[Any],
        message: str,
        recent_messages: list[TranscriptMessage],
        allowed_fields: frozenset[str] | None = None,
    ) -> ExtractionResult:
        """Return structured fields for this message. Does not write the database."""
        return await self._extractor.extract(
            workflow_id=workflow_id,
            known_fields=dict(known_fields),
            missing_fields=list(missing_fields),
            message=message,
            recent_messages=recent_messages,
            allowed_fields=allowed_fields,
        )

    async def extract_from_context(
        self,
        context: ConversationContext,
        message: str,
    ) -> ExtractionResult:
        """Extract using the turn context loaded by the conversation service."""
        return await self.extract(
            workflow_id=context.workflow_id,
            known_fields=context.qualification_fields,
            missing_fields=context.missing_fields,
            message=message,
            recent_messages=context.recent_messages,
        )

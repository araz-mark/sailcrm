"""One structured extraction call for the latest customer message."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.context.models import TranscriptMessage
from backend.services.chatbot.src.core.extraction.models import ExtractionResult
from backend.services.chatbot.src.core.extraction.prompts import build_extraction_prompt
from backend.services.chatbot.src.core.llm.provider import StructuredLLM


class Extractor:
    """Call the model for fields, corrections, and side questions."""

    def __init__(self, llm: StructuredLLM) -> None:
        self._llm = llm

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
        """Return structured extraction. Does not write qualification state."""
        system, user = build_extraction_prompt(
            workflow_id=workflow_id,
            known_fields=known_fields,
            missing_fields=missing_fields,
            message=message,
            recent_messages=recent_messages,
            allowed_fields=allowed_fields,
        )
        data = await self._llm.complete_structured(
            system,
            user,
            ExtractionResult,
            allowed_fields=allowed_fields,
        )
        return restrict_extraction(ExtractionResult.model_validate(data), allowed_fields)


def restrict_extraction(
    result: ExtractionResult,
    allowed: frozenset[str] | None,
) -> ExtractionResult:
    """Keep only keys that belong to the active workflow."""
    if allowed is None:
        return result
    fields = {
        key: value for key, value in result.extracted_fields.items() if key in allowed
    }
    corrections = [item for item in result.corrections if item.field in allowed]
    return result.model_copy(
        update={"extracted_fields": fields, "corrections": corrections}
    )

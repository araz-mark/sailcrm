"""Detect the customer language and keep it until they switch."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.services.chatbot.src.base.exceptions import LlmOutputError
from backend.services.chatbot.src.core.context.models import TranscriptMessage
from backend.services.chatbot.src.core.llm.provider import StructuredLLM
from backend.services.chatbot.src.domain.enums import ConversationLanguage

_DETECT_SYSTEM = (
    "Choose the customer's language from the latest messages. "
    "language is one of roman_urdu, urdu, or english. "
    "Roman Urdu is Urdu written in Latin letters. "
    "Set switched to true only when current_language is already set and the "
    "latest message clearly uses a different language. "
    "Return JSON only."
)


class LanguageDetection(BaseModel):
    """Structured language choice. This is not the customer reply."""

    model_config = ConfigDict(extra="ignore", title="LanguageDetection")

    language: ConversationLanguage = Field(
        ..., description="roman_urdu, urdu, or english"
    )
    switched: bool = Field(
        False,
        description="True only when the customer changed away from current_language",
    )


def coerce_language(value: str | None) -> ConversationLanguage:
    """Return a stored language, or Roman Urdu when nothing valid is stored."""
    if not value:
        return ConversationLanguage.ROMAN_URDU
    try:
        return ConversationLanguage(value)
    except ValueError:
        return ConversationLanguage.ROMAN_URDU


async def detect_language(
    client: StructuredLLM,
    *,
    current: str | None,
    message: str,
    recent_messages: list[TranscriptMessage] | None = None,
) -> ConversationLanguage:
    """Read the latest messages. Keep the stored language until the customer switches."""
    stored = coerce_language(current) if current else None
    recent = [
        item.content
        for item in (recent_messages or [])
        if getattr(item, "content", None)
    ][-5:]
    try:
        raw = await client.complete_structured(
            _DETECT_SYSTEM,
            _detection_user(current=current, message=message, recent=recent),
            LanguageDetection,
        )
    except LlmOutputError:
        return stored or ConversationLanguage.ROMAN_URDU
    detected = LanguageDetection.model_validate(raw)
    if stored is not None and not detected.switched:
        return stored
    return detected.language


def _detection_user(
    *,
    current: str | None,
    message: str,
    recent: list[str],
) -> str:
    payload: dict[str, Any] = {
        "current_language": current,
        "latest_message": message,
        "recent_messages": recent,
    }
    return json.dumps(payload, ensure_ascii=False)

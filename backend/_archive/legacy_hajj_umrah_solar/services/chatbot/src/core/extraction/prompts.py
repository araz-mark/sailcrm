"""Prompt for the active workflow slice only."""

from __future__ import annotations

import json
from typing import Any

from backend.services.chatbot.src.core.context.models import TranscriptMessage

TRANSCRIPT_LIMIT = 8

_SYSTEM = (
    "You extract structured travel qualification fields from one customer message. "
    "Field names stay English. Return JSON with keys intent, extracted_fields, "
    "corrections, questions, question_topic, user_request, and confidence. "
    "Put newly stated values in extracted_fields. "
    "When the customer changes a known field, add a correction with field, old_value, "
    "and new_value. "
    "Leave extracted_fields empty when the message does not provide qualification data. "
    "Put side questions in questions. "
    "question_topic is knowledge, pricing, state, or null. "
    "knowledge is policy, FAQ, visa guidance text, a hotel description, "
    "or agency information. "
    "pricing is a live price, total, availability, or package calculation. "
    "state is a question about a qualification field. "
    "Use null when the message is not a question. "
    "A price or a total is pricing, never knowledge. "
    "Dates use YYYY-MM-DD. "
    "When Allowed fields is present, extracted_fields and corrections may use only those keys. "
    "Leave a listed field out when the customer did not state it. "
    "A month name alone is not a date. "
    "Do not invent prices, availability, visa rules, or fields the customer did not state."
)


def build_extraction_prompt(
    *,
    workflow_id: str | None,
    known_fields: dict[str, Any],
    missing_fields: list[Any],
    message: str,
    recent_messages: list[TranscriptMessage],
    allowed_fields: frozenset[str] | None = None,
) -> tuple[str, str]:
    """Build the system and user prompts for the current workflow only."""
    lines = [
        f"Current workflow: {workflow_id or 'unknown'}",
        "Known fields: " + json.dumps(known_fields, default=str, sort_keys=True),
        "Missing fields: " + json.dumps(list(missing_fields), default=str),
    ]
    if allowed_fields is not None:
        lines.append(
            "Allowed fields: " + json.dumps(sorted(allowed_fields), default=str)
        )
    lines.append("Recent messages:")
    transcript = _chronological_window(recent_messages, TRANSCRIPT_LIMIT)
    if transcript:
        lines.extend(f"{item.sender_type}: {item.content}" for item in transcript)
    else:
        lines.append("(none)")
    lines.append("Latest user message:")
    lines.append(message)
    return _SYSTEM, "\n".join(lines)


def _chronological_window(
    messages: list[TranscriptMessage],
    limit: int,
) -> list[TranscriptMessage]:
    """Return the newest ``limit`` messages, oldest first.

    Memory loads WhatsApp history newest first.
    """
    if limit <= 0:
        return []
    return list(reversed(messages[:limit]))

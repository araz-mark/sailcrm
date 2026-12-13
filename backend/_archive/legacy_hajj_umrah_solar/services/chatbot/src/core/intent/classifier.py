"""Ask the model what the customer means. No keyword table."""

from __future__ import annotations

import json
from typing import Any

from backend.services.chatbot.src.core.intent.models import IntentClassification
from backend.services.chatbot.src.core.llm.provider import StructuredLLM

_SYSTEM = (
    "You classify one customer message for a travel agency. "
    "Return JSON with lead_type, sub_type, intent, and confidence. "
    "lead_type is umrah, flight, visa, hotel, or null. "
    "sub_type is catalog or custom when lead_type is umrah, otherwise null. "
    "intent is one of provide_information, correct_information, ask_side_question, "
    "request_human, select_option, out_of_scope. "
    "confidence is a number from 0 to 1. "
    "Umrah is a package with travellers. Catalog is a ready-made package list. "
    "Custom is a package built from nights, room type, sharing, and transport. "
    "A traveller count with a hotel star or a month is umrah, not hotel. "
    "Flight is a ticket and needs a destination or one-way versus return. "
    "Visa is an Umrah visa, not a package. "
    "Hotel is a Makkah or Madinah stay only and does not collect traveller counts. "
    "When unsure, choose umrah. When umrah subtype is unclear, choose catalog. "
    "Use the current qualification only as context. Do not extract field values."
)


class IntentClassifier:
    """Classify lead type and intent from the latest message and known state."""

    def __init__(self, llm: StructuredLLM) -> None:
        self._llm = llm

    async def classify(
        self,
        *,
        message: str,
        lead_type: str | None,
        sub_type: str | None,
        workflow_id: str | None,
        known_fields: dict[str, Any],
    ) -> IntentClassification:
        """Return the structured classification for this message."""
        user = "\n".join(
            [
                f"Current workflow: {workflow_id or 'unknown'}",
                f"Current lead_type: {lead_type or 'unknown'}",
                f"Current sub_type: {sub_type or 'unknown'}",
                "Known fields: "
                + json.dumps(known_fields, default=str, sort_keys=True),
                "Latest user message:",
                message,
            ]
        )
        data = await self._llm.complete_structured(_SYSTEM, user, IntentClassification)
        return IntentClassification.model_validate(data)

"""Decide when a classification may update the stored lead type."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.intent.classifier import IntentClassifier
from backend.services.chatbot.src.core.intent.models import (
    CustomerIntent,
    IntentClassification,
    IntentResolution,
)
from backend.services.chatbot.src.domain.enums import LeadDomain
from backend.services.chatbot.src.domain.models import ChatbotQualification


class IntentService:
    """Classify every turn so a topic change is a model decision.

    The model decides whether the customer switched domain. This service writes
    ``lead_type`` and ``sub_type`` only when that does not replace an in-progress
    domain. Moving the previous inquiry into the summary belongs to the workflow
    engine.
    """

    def __init__(self, classifier: IntentClassifier) -> None:
        self._classifier = classifier

    async def classify(
        self,
        qualification: ChatbotQualification,
        *,
        message: str,
        workflow_id: str | None,
        known_fields: dict[str, Any],
    ) -> IntentResolution:
        """Classify the message. Does not write the qualification."""
        classification = await self._classifier.classify(
            message=message,
            lead_type=qualification.lead_type,
            sub_type=qualification.sub_type,
            workflow_id=workflow_id,
            known_fields=known_fields,
        )
        return IntentResolution(
            classification=classification,
            topic_switch=_is_topic_switch(qualification, classification),
        )

    @staticmethod
    def apply(
        qualification: ChatbotQualification,
        resolution: IntentResolution,
    ) -> None:
        """Store lead type and subtype when the current inquiry has not switched domain."""
        if resolution.topic_switch:
            return
        classification = resolution.classification
        if qualification.lead_type is None and classification.lead_type is not None:
            qualification.lead_type = classification.lead_type.value
        if (
            classification.sub_type is not None
            and qualification.lead_type == LeadDomain.UMRAH.value
            and qualification.sub_type != classification.sub_type
        ):
            qualification.sub_type = classification.sub_type


def _is_topic_switch(
    qualification: ChatbotQualification,
    classification: IntentClassification,
) -> bool:
    new_lead = (
        classification.lead_type.value if classification.lead_type is not None else None
    )
    if qualification.lead_type is None or new_lead is None:
        return False
    if new_lead == qualification.lead_type:
        return False
    return classification.intent != CustomerIntent.ASK_SIDE_QUESTION

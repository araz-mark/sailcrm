"""Run understanding for one message, then write only accepted values."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from backend.services.chatbot.src.core.context.models import TranscriptMessage
from backend.services.chatbot.src.core.extraction.extractor import restrict_extraction
from backend.services.chatbot.src.core.extraction.models import ExtractionResult
from backend.services.chatbot.src.core.extraction.service import ExtractionService
from backend.services.chatbot.src.core.intent.models import IntentResolution
from backend.services.chatbot.src.core.intent.routing import route_inquiry
from backend.services.chatbot.src.core.intent.service import IntentService
from backend.services.chatbot.src.core.validation.models import ValidationOutcome
from backend.services.chatbot.src.core.validation.service import ValidationService
from backend.services.chatbot.src.core.workflow.engine import WorkflowEngine
from backend.services.chatbot.src.domain.enums import LeadDomain, QualificationStatus
from backend.services.chatbot.src.domain.models import ChatbotQualification
from backend.services.chatbot.src.domains.registry import DomainRegistry


@dataclass
class Interpretation:
    """Intent, extraction, and validation for one customer message."""

    intent: IntentResolution
    extraction: ExtractionResult
    validation: ValidationOutcome


@dataclass(frozen=True)
class _ExtractScope:
    """The active workflow slice. An empty allowed set accepts no new keys."""

    workflow_id: str | None
    known_fields: dict[str, Any]
    missing_fields: list[Any]
    allowed_fields: frozenset[str] | None


class UnderstandingService:
    """Classify and extract before any qualification write.

    ``LlmOutputError`` leaves stored fields, lead type, and the audit log unchanged.
    The workflow engine later turns ``validation.action`` into the next step.
    """

    def __init__(
        self,
        intent: IntentService,
        extraction: ExtractionService,
        validation: ValidationService,
        registry: DomainRegistry | None = None,
        engine: WorkflowEngine | None = None,
    ) -> None:
        self._intent = intent
        self._extraction = extraction
        self._validation = validation
        self._registry = registry
        self._engine = engine or WorkflowEngine()

    async def interpret(
        self,
        qualification: ChatbotQualification,
        *,
        message: str,
        workflow_id: str | None,
        missing_fields: list[Any],
        recent_messages: list[TranscriptMessage] | None = None,
        whatsapp_message_id: UUID | None = None,
    ) -> Interpretation:
        """Understand one message and persist only values the validator accepts."""
        known_fields = dict(qualification.fields or {})
        resolution = await self._intent.classify(
            qualification,
            message=message,
            workflow_id=workflow_id,
            known_fields=known_fields,
        )
        scope = self._scope(
            qualification,
            resolution,
            workflow_id=workflow_id,
            missing_fields=missing_fields,
            known_fields=known_fields,
        )
        extracted = await self._extraction.extract(
            workflow_id=scope.workflow_id,
            known_fields=scope.known_fields,
            missing_fields=scope.missing_fields,
            message=message,
            recent_messages=list(recent_messages or []),
            allowed_fields=scope.allowed_fields,
        )
        if self._registry is None:
            self._intent.apply(qualification, resolution)
        elif not resolution.topic_switch:
            extracted = self._commit_route(qualification, resolution, extracted)
        if resolution.topic_switch:
            return Interpretation(
                intent=resolution,
                extraction=extracted,
                validation=ValidationOutcome(),
            )
        outcome = await self._validation.apply(
            qualification,
            extracted,
            whatsapp_message_id=whatsapp_message_id,
        )
        return Interpretation(
            intent=resolution,
            extraction=extracted,
            validation=outcome,
        )

    def _scope(
        self,
        qualification: ChatbotQualification,
        resolution: IntentResolution,
        *,
        workflow_id: str | None,
        missing_fields: list[Any],
        known_fields: dict[str, Any],
    ) -> _ExtractScope:
        """Load the lead type's fields before extraction. Unknown keys stay closed."""
        if self._registry is None:
            return _ExtractScope(
                workflow_id,
                known_fields,
                list(missing_fields),
                None,
            )
        if resolution.topic_switch:
            classification = resolution.classification
            lead_type = (
                classification.lead_type.value
                if classification.lead_type is not None
                else None
            )
            sub_type = (
                classification.sub_type
                if lead_type == LeadDomain.UMRAH.value
                else None
            )
            definition = (
                self._registry.resolve(lead_type, sub_type)
                if lead_type is not None
                else None
            )
            stored: dict[str, Any] = {}
        else:
            definition = self._registry.resolve(
                qualification.lead_type,
                qualification.sub_type,
            )
            stored = dict(qualification.fields or {})
        if definition is None:
            return _ExtractScope(workflow_id, stored, list(missing_fields), frozenset())
        decision = self._engine.decide(fields=stored, definition=definition)
        return _ExtractScope(
            definition.workflow_id,
            stored,
            list(decision.missing_fields),
            definition.collectible_fields(),
        )

    async def begin_switched_inquiry(
        self,
        qualification: ChatbotQualification,
        interpretation: Interpretation,
        *,
        whatsapp_message_id: UUID | None = None,
    ) -> Interpretation:
        """Keep the previous inquiry in the summary, then start the new lead type.

        The caller snapshots the old fields first. This method clears them so a
        hotel field from the previous inquiry is not copied onto the new lead.
        Values in this message are accepted only when the new domain allows them.
        """
        classification = interpretation.intent.classification
        if classification.lead_type is None:
            return interpretation
        qualification.lead_type = classification.lead_type.value
        if qualification.lead_type == LeadDomain.UMRAH.value:
            qualification.sub_type = classification.sub_type
        else:
            qualification.sub_type = None
        qualification.fields = {}
        qualification.missing_fields = []
        qualification.status = QualificationStatus.QUALIFYING.value
        outcome = await self._validation.apply(
            qualification,
            interpretation.extraction,
            whatsapp_message_id=whatsapp_message_id,
        )
        outcome.clarifications = [
            item
            for item in outcome.clarifications
            if "not part of the active workflow" not in item.reason
        ]
        return Interpretation(
            intent=interpretation.intent,
            extraction=interpretation.extraction,
            validation=outcome,
        )

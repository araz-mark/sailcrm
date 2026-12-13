"""Apply accepted extraction to qualification state and the field audit."""

from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID

from backend.services.chatbot.src.core.extraction.models import ExtractionResult
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.validation.engine import ValidationEngine
from backend.services.chatbot.src.core.validation.models import (
    ClarificationRequest,
    FieldRules,
    ValidationOutcome,
)
from backend.services.chatbot.src.domain.models import (
    ChatbotFieldAudit,
    ChatbotQualification,
)


class DomainValidator(Protocol):
    """Extra checks a lead type adds on top of the shared engine."""

    def applies(self, qualification: ChatbotQualification) -> bool:
        """Return True when this inquiry uses these rules."""

    def validate(
        self,
        *,
        current_fields: dict[str, Any],
        updates: dict[str, Any],
        sub_type: str | None,
    ) -> ValidationOutcome:
        """Accept, reject, or clarify with the domain rules."""


class ValidationService:
    """Validate extracted values and write only the ones that pass."""

    def __init__(
        self,
        memory: MemoryService,
        engine: ValidationEngine | None = None,
        rules: FieldRules | None = None,
        domain: DomainValidator | None = None,
        domains: list[DomainValidator] | None = None,
    ) -> None:
        self._memory = memory
        self._engine = engine or ValidationEngine(rules)
        if domains is not None:
            self._domains = list(domains)
        elif domain is not None:
            self._domains = [domain]
        else:
            self._domains = []

    async def apply(
        self,
        qualification: ChatbotQualification,
        extraction: ExtractionResult,
        *,
        whatsapp_message_id: UUID | None = None,
    ) -> ValidationOutcome:
        """Store accepted values. Rejected values leave the previous value in place."""
        current = dict(qualification.fields or {})
        updates = _proposed_updates(extraction)
        domain = next(
            (item for item in self._domains if item.applies(qualification)),
            None,
        )
        if domain is not None:
            outcome = domain.validate(
                current_fields=current,
                updates=updates,
                sub_type=qualification.sub_type,
            )
        else:
            outcome = self._engine.validate(
                current_fields=current,
                updates=updates,
            )
        outcome.questions = list(extraction.questions)
        outcome.user_request = extraction.user_request
        for question in extraction.questions:
            outcome.clarifications.append(
                ClarificationRequest(field="question", reason=question)
            )
        updated = dict(current)
        changed = False
        for field_name in outcome.removed:
            if field_name not in updated:
                continue
            old_value = updated.pop(field_name)
            changed = True
            await self._memory.add_field_audit(
                ChatbotFieldAudit(
                    tenant_id=qualification.tenant_id,
                    conversation_id=qualification.conversation_id,
                    whatsapp_message_id=whatsapp_message_id,
                    field_name=field_name,
                    old_value=old_value,
                    new_value=None,
                )
            )
        for field_name, value in outcome.accepted.items():
            old_value = updated.get(field_name)
            if old_value == value:
                continue
            updated[field_name] = value
            changed = True
            await self._memory.add_field_audit(
                ChatbotFieldAudit(
                    tenant_id=qualification.tenant_id,
                    conversation_id=qualification.conversation_id,
                    whatsapp_message_id=whatsapp_message_id,
                    field_name=field_name,
                    old_value=old_value,
                    new_value=value,
                )
            )
        if changed:
            qualification.fields = updated
            await self._memory.flush()
        return outcome.close()


def _proposed_updates(extraction: ExtractionResult) -> dict[str, Any]:
    updates = dict(extraction.extracted_fields)
    for correction in extraction.corrections:
        updates[correction.field] = correction.new_value
    return updates

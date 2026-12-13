"""Visa workflow: three question groups, then a visa quote and lead."""

from __future__ import annotations

from backend.services.chatbot.src.core.workflow.models import WorkflowDefinition
from backend.services.chatbot.src.domain.enums import LeadDomain
from backend.services.chatbot.src.domains.registry import DomainRegistry
from backend.services.chatbot.src.domains.visas.schemas import (
    QUOTE_VISA,
    VISA_GROUPS,
    VISA_OPTIONAL_FIELDS,
    VISA_REQUIRED_FIELDS,
    VISA_WORKFLOW_ID,
)


def visa_workflow() -> WorkflowDefinition:
    """Required Umrah visa fields. The quote runs only when nothing is missing."""
    return WorkflowDefinition(
        workflow_id=VISA_WORKFLOW_ID,
        lead_type=LeadDomain.VISA.value,
        sub_type=None,
        required_fields=VISA_REQUIRED_FIELDS,
        optional_fields=VISA_OPTIONAL_FIELDS,
        question_groups=VISA_GROUPS,
        allowed_tools=(QUOTE_VISA,),
        completion_tool=QUOTE_VISA,
    )


def register_visas(registry: DomainRegistry) -> None:
    """Add the visa workflow. The orchestrator resolves it by lead type."""
    registry.register(visa_workflow())

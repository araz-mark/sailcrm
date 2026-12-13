"""Hotel workflow: city dates, star, room, and sharing, then a hotel quote."""

from __future__ import annotations

from backend.services.chatbot.src.core.workflow.models import WorkflowDefinition
from backend.services.chatbot.src.domain.enums import LeadDomain
from backend.services.chatbot.src.domains.hotels.schemas import (
    HOTEL_CONDITIONAL_FIELDS,
    HOTEL_DEPENDENCIES,
    HOTEL_GROUPS,
    HOTEL_REQUIRED_FIELDS,
    HOTEL_WORKFLOW_ID,
    QUOTE_HOTEL,
)
from backend.services.chatbot.src.domains.registry import DomainRegistry


def hotel_workflow() -> WorkflowDefinition:
    """Required hotel fields. The quote runs only when nothing is missing."""
    return WorkflowDefinition(
        workflow_id=HOTEL_WORKFLOW_ID,
        lead_type=LeadDomain.HOTEL.value,
        sub_type=None,
        required_fields=HOTEL_REQUIRED_FIELDS,
        conditional_fields=HOTEL_CONDITIONAL_FIELDS,
        question_groups=HOTEL_GROUPS,
        dependencies=HOTEL_DEPENDENCIES,
        allowed_tools=(QUOTE_HOTEL,),
        completion_tool=QUOTE_HOTEL,
    )


def register_hotels(registry: DomainRegistry) -> None:
    """Add the hotel workflow. The orchestrator resolves it by lead type."""
    registry.register(hotel_workflow())

"""Flight workflow: five question groups, then a flight quote and lead."""

from __future__ import annotations

from backend.services.chatbot.src.core.workflow.models import WorkflowDefinition
from backend.services.chatbot.src.domain.enums import LeadDomain
from backend.services.chatbot.src.domains.flights.schemas import (
    FLIGHT_CONDITIONAL_FIELDS,
    FLIGHT_DEPENDENCIES,
    FLIGHT_GROUPS,
    FLIGHT_OPTIONAL_FIELDS,
    FLIGHT_REQUIRED_FIELDS,
    FLIGHT_WORKFLOW_ID,
    QUOTE_FLIGHT,
)
from backend.services.chatbot.src.domains.registry import DomainRegistry


def flight_workflow() -> WorkflowDefinition:
    """Required flight fields. The quote runs only when nothing is missing."""
    return WorkflowDefinition(
        workflow_id=FLIGHT_WORKFLOW_ID,
        lead_type=LeadDomain.FLIGHT.value,
        sub_type=None,
        required_fields=FLIGHT_REQUIRED_FIELDS,
        optional_fields=FLIGHT_OPTIONAL_FIELDS,
        conditional_fields=FLIGHT_CONDITIONAL_FIELDS,
        question_groups=FLIGHT_GROUPS,
        dependencies=FLIGHT_DEPENDENCIES,
        allowed_tools=(QUOTE_FLIGHT,),
        completion_tool=QUOTE_FLIGHT,
    )


def register_flights(registry: DomainRegistry) -> None:
    """Add the flight workflow. The orchestrator resolves it by lead type."""
    registry.register(flight_workflow())

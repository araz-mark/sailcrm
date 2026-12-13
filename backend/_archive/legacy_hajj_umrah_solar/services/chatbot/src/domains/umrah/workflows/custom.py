"""Custom Umrah workflow: nine question groups, then package calculation."""

from __future__ import annotations

from backend.services.chatbot.src.core.workflow.models import WorkflowDefinition
from backend.services.chatbot.src.domain.enums import LeadDomain, UmrahSubType
from backend.services.chatbot.src.domains.umrah.schemas import (
    CALCULATE_CUSTOM_PACKAGE,
    CUSTOM_CONDITIONAL_FIELDS,
    CUSTOM_DEPENDENCIES,
    CUSTOM_GROUPS,
    CUSTOM_OPTIONAL_FIELDS,
    CUSTOM_REQUIRED_FIELDS,
    CUSTOM_WORKFLOW_ID,
)


def custom_workflow() -> WorkflowDefinition:
    """Required custom fields. The calculator runs only when nothing is missing."""
    return WorkflowDefinition(
        workflow_id=CUSTOM_WORKFLOW_ID,
        lead_type=LeadDomain.UMRAH.value,
        sub_type=UmrahSubType.CUSTOM.value,
        required_fields=CUSTOM_REQUIRED_FIELDS,
        optional_fields=CUSTOM_OPTIONAL_FIELDS,
        conditional_fields=CUSTOM_CONDITIONAL_FIELDS,
        question_groups=CUSTOM_GROUPS,
        dependencies=CUSTOM_DEPENDENCIES,
        allowed_tools=(CALCULATE_CUSTOM_PACKAGE,),
        completion_tool=CALCULATE_CUSTOM_PACKAGE,
    )

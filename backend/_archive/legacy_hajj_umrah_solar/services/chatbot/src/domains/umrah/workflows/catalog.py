"""Catalog Umrah workflow: list filters, then catalog search."""

from __future__ import annotations

from backend.services.chatbot.src.core.workflow.models import WorkflowDefinition
from backend.services.chatbot.src.domain.enums import LeadDomain, UmrahSubType
from backend.services.chatbot.src.domains.umrah.schemas import (
    CATALOG_GROUPS,
    CATALOG_OPTIONAL_FIELDS,
    CATALOG_REQUIRED_FIELDS,
    CATALOG_WORKFLOW_ID,
    SEARCH_CATALOG_PACKAGES,
)


def catalog_workflow() -> WorkflowDefinition:
    """Preferences the package list can filter on, then catalog search."""
    return WorkflowDefinition(
        workflow_id=CATALOG_WORKFLOW_ID,
        lead_type=LeadDomain.UMRAH.value,
        sub_type=UmrahSubType.CATALOG.value,
        required_fields=CATALOG_REQUIRED_FIELDS,
        optional_fields=CATALOG_OPTIONAL_FIELDS,
        question_groups=CATALOG_GROUPS,
        allowed_tools=(SEARCH_CATALOG_PACKAGES,),
        completion_tool=SEARCH_CATALOG_PACKAGES,
    )

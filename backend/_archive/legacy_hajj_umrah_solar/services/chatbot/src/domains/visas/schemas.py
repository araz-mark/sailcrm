"""Umrah visa question groups. Nationality and purpose are not collected."""

from __future__ import annotations

from backend.services.chatbot.src.core.workflow.models import QuestionGroup

VISA_TRANSPORT_OPTIONS = frozenset({"with_transport", "without_transport"})
VISA_DAY_COUNTS = frozenset({30, 60, 90})
QUOTE_VISA = "quote_visa"
VISA_WORKFLOW_ID = "visa.umrah"

VISA_REQUIRED_FIELDS = (
    "adults",
    "visa_transport_option",
    "visa_days",
)
VISA_OPTIONAL_FIELDS = ("children", "infants")
VISA_GROUPS = (
    QuestionGroup(("adults", "children", "infants"), "passengers"),
    QuestionGroup(("visa_transport_option",), "visa transport"),
    QuestionGroup(("visa_days",), "visa days"),
)
VISA_ALLOWED_FIELDS = frozenset((*VISA_REQUIRED_FIELDS, *VISA_OPTIONAL_FIELDS))

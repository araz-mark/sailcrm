"""Flight question groups. Cabin class and airline are not collected."""

from __future__ import annotations

from backend.services.chatbot.src.core.workflow.models import (
    ConditionalField,
    QuestionGroup,
)

FLIGHT_TYPES = frozenset({"one_way", "return"})
QUOTE_FLIGHT = "quote_flight"
FLIGHT_WORKFLOW_ID = "flight.inquiry"

FLIGHT_REQUIRED_FIELDS = (
    "flight_type",
    "destination",
    "departure_city",
    "departure_date",
    "adults",
)
FLIGHT_OPTIONAL_FIELDS = ("children", "infants")
FLIGHT_CONDITIONAL_FIELDS = (
    ConditionalField.when_equals("return_date", flight_type="return"),
)
FLIGHT_GROUPS = (
    QuestionGroup(("flight_type",), "one way or return"),
    QuestionGroup(("destination",), "destination"),
    QuestionGroup(("departure_city",), "departure city"),
    QuestionGroup(("departure_date", "return_date"), "travel dates"),
    QuestionGroup(("adults", "children", "infants"), "passengers"),
)
FLIGHT_DEPENDENCIES = (("flight_type", "return_date"),)
FLIGHT_ALLOWED_FIELDS = frozenset(
    (*FLIGHT_REQUIRED_FIELDS, *FLIGHT_OPTIONAL_FIELDS, "return_date")
)

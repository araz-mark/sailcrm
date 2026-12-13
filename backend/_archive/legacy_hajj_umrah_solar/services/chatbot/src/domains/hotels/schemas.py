"""Makkah and Madinah hotel question groups. Passenger counts are not collected."""

from __future__ import annotations

from backend.services.chatbot.src.core.workflow.models import (
    ConditionalField,
    QuestionGroup,
)

HOTEL_CATEGORIES = frozenset({"5_star", "4_star", "3_star", "2_star", "economy"})
ROOM_TYPES = frozenset({"quint", "quad", "triple", "double"})
SHARING_TYPES = frozenset({"private", "sharing"})
QUOTE_HOTEL = "quote_hotel"
HOTEL_WORKFLOW_ID = "hotel.stay"

HOTEL_REQUIRED_FIELDS = (
    "hotel_category",
    "room_type",
    "sharing_type",
    "stay_selected",
)
HOTEL_CONDITIONAL_FIELDS = (
    ConditionalField.required_unless("makkah_check_in", makkah_declined=True),
    ConditionalField.required_unless("makkah_check_out", makkah_declined=True),
    ConditionalField.required_unless("madinah_check_in", madinah_declined=True),
    ConditionalField.required_unless("madinah_check_out", madinah_declined=True),
)
HOTEL_GROUPS = (
    QuestionGroup(("makkah_check_in", "makkah_check_out"), "Makkah dates"),
    QuestionGroup(("madinah_check_in", "madinah_check_out"), "Madinah dates"),
    QuestionGroup(("stay_selected",), "city"),
    QuestionGroup(("hotel_category",), "hotel category"),
    QuestionGroup(("room_type",), "room type"),
    QuestionGroup(("sharing_type",), "sharing type"),
)
HOTEL_DEPENDENCIES = (
    ("makkah_check_in", "makkah_check_out"),
    ("madinah_check_in", "madinah_check_out"),
)
HOTEL_ALLOWED_FIELDS = frozenset(
    (
        *HOTEL_REQUIRED_FIELDS,
        "makkah_check_in",
        "makkah_check_out",
        "madinah_check_in",
        "madinah_check_out",
        "makkah_declined",
        "madinah_declined",
    )
)

CITY_DATES = (
    ("makkah_check_in", "makkah_check_out", "makkah_declined"),
    ("madinah_check_in", "madinah_check_out", "madinah_declined"),
)

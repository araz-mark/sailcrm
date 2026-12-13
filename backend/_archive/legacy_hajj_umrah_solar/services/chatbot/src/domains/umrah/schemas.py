"""Custom and catalog Umrah fields, groups, enums, and dependencies."""

from __future__ import annotations

from backend.services.chatbot.src.core.workflow.models import (
    ConditionalField,
    QuestionGroup,
)

HOTEL_CATEGORIES = frozenset({"5_star", "4_star", "3_star", "2_star", "economy"})
ROOM_TYPES = frozenset({"double", "triple", "quad", "quint"})
SHARING_TYPES = frozenset({"private", "sharing"})
TRANSPORT_TYPES = frozenset({"private", "sharing", "none"})
ZIYARAT_TYPES = frozenset({"private", "sharing"})

CUSTOM_REQUIRED_FIELDS = (
    "adults",
    "departure_city",
    "departure_date",
    "return_date",
    "makkah_nights",
    "madinah_nights",
    "makkah_hotel_category",
    "madinah_hotel_category",
    "room_type",
    "sharing_type",
    "transport_type",
    "ziyarat_required",
)
CUSTOM_OPTIONAL_FIELDS = ("children", "infants")
CUSTOM_CONDITIONAL_FIELDS = (
    ConditionalField.when_equals("ziyarat_type", ziyarat_required=True),
)
CUSTOM_GROUPS = (
    QuestionGroup(("adults", "children", "infants"), "passengers"),
    QuestionGroup(("departure_city",), "departure city"),
    QuestionGroup(("departure_date", "return_date"), "travel dates"),
    QuestionGroup(("makkah_nights", "madinah_nights"), "nights"),
    QuestionGroup(
        ("makkah_hotel_category", "madinah_hotel_category"),
        "hotel category",
    ),
    QuestionGroup(("room_type",), "room type"),
    QuestionGroup(("sharing_type",), "sharing type"),
    QuestionGroup(("transport_type",), "transport"),
    QuestionGroup(("ziyarat_required", "ziyarat_type"), "ziyarat"),
)
CUSTOM_DEPENDENCIES = (
    ("departure_date", "makkah_nights"),
    ("return_date", "makkah_nights"),
    ("departure_date", "madinah_nights"),
    ("return_date", "madinah_nights"),
    ("adults", "room_type"),
)
CUSTOM_ALLOWED_FIELDS = frozenset(
    (*CUSTOM_REQUIRED_FIELDS, *CUSTOM_OPTIONAL_FIELDS, "ziyarat_type")
)

CATALOG_REQUIRED_FIELDS = (
    "adults",
    "departure_city",
    "departure_date",
    "return_date",
    "hotel_category",
)
CATALOG_OPTIONAL_FIELDS = ("children", "infants")
CATALOG_GROUPS = (
    QuestionGroup(("adults", "children", "infants"), "passengers"),
    QuestionGroup(("departure_city",), "departure city"),
    QuestionGroup(("departure_date", "return_date"), "travel dates"),
    QuestionGroup(("hotel_category",), "hotel category"),
)
CATALOG_ALLOWED_FIELDS = frozenset((*CATALOG_REQUIRED_FIELDS, *CATALOG_OPTIONAL_FIELDS))

CALCULATE_CUSTOM_PACKAGE = "calculate_custom_package"
SEARCH_CATALOG_PACKAGES = "search_catalog_packages"
CUSTOM_WORKFLOW_ID = "umrah.custom"
CATALOG_WORKFLOW_ID = "umrah.catalog"

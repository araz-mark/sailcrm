"""Choose lead type from filled workflow fields. The classifier does not override this."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from backend.services.chatbot.src.core.intent.models import IntentClassification
from backend.services.chatbot.src.core.workflow.models import WorkflowDefinition
from backend.services.chatbot.src.domain.enums import LeadDomain, UmrahSubType

CONFIDENT = 0.7
PACKAGE_FIELDS = frozenset(
    {
        "adults",
        "children",
        "infants",
        "hotel_category",
        "departure_city",
        "departure_date",
        "return_date",
    }
)
FLIGHT_FIELDS = frozenset({"flight_type", "destination"})
VISA_FIELDS = frozenset({"visa_days", "visa_transport_option"})
HOTEL_DATE_FIELDS = frozenset(
    {
        "makkah_check_in",
        "makkah_check_out",
        "madinah_check_in",
        "madinah_check_out",
    }
)
CUSTOM_FIELDS = frozenset(
    {
        "makkah_nights",
        "madinah_nights",
        "makkah_hotel_category",
        "madinah_hotel_category",
        "room_type",
        "sharing_type",
        "transport_type",
        "ziyarat_required",
        "ziyarat_type",
    }
)


@dataclass(frozen=True)
class RoutedInquiry:
    """Lead type and subtype the application will store."""

    lead_type: str | None
    sub_type: str | None


def route_inquiry(
    *,
    definitions: tuple[WorkflowDefinition, ...] | list[WorkflowDefinition],
    filled: dict[str, Any],
    classification: IntentClassification,
    current_lead: str | None,
    current_sub: str | None,
) -> RoutedInquiry:
    """Keep only workflows that can store every filled key, then apply V1 defaults.

    Umrah catalog is the default. Flight, visa, and hotel win only from their
    own fields, or from a confident classifier when no package fields were filled.
    """
    keys = frozenset(name for name, value in filled.items() if _present(value))
    catalog = _definition(definitions, LeadDomain.UMRAH.value, UmrahSubType.CATALOG.value)
    custom_only = keys
    if catalog is not None:
        custom_only = keys - catalog.collectible_fields()
    if current_lead and current_lead != LeadDomain.UMRAH.value:
        return RoutedInquiry(current_lead, None)
    if current_lead == LeadDomain.UMRAH.value:
        return RoutedInquiry(
            LeadDomain.UMRAH.value,
            _umrah_sub_type(
                keys=keys,
                custom_only=custom_only,
                classification=classification,
                current_sub=current_sub,
            ),
        )

    compatible = _compatible(definitions, keys)
    lead = _lead_type(keys, compatible, classification)
    if lead != LeadDomain.UMRAH.value:
        return RoutedInquiry(lead, None)
    return RoutedInquiry(
        LeadDomain.UMRAH.value,
        _umrah_sub_type(
            keys=keys,
            custom_only=custom_only,
            classification=classification,
            current_sub=current_sub,
        ),
    )


def _lead_type(
    keys: frozenset[str],
    compatible: list[WorkflowDefinition],
    classification: IntentClassification,
) -> str | None:
    leads = {item.lead_type for item in compatible}
    named = (
        classification.lead_type.value if classification.lead_type is not None else None
    )
    confident = classification.confidence >= CONFIDENT and named is not None
    package = bool(keys & PACKAGE_FIELDS)

    if keys & FLIGHT_FIELDS and LeadDomain.FLIGHT.value in leads:
        return LeadDomain.FLIGHT.value
    if keys & VISA_FIELDS and LeadDomain.VISA.value in leads:
        return LeadDomain.VISA.value
    if (
        keys & HOTEL_DATE_FIELDS
        and "adults" not in keys
        and LeadDomain.HOTEL.value in leads
    ):
        return LeadDomain.HOTEL.value
    if package and LeadDomain.UMRAH.value in leads:
        return LeadDomain.UMRAH.value
    if package:
        return LeadDomain.UMRAH.value
    if confident and named in leads:
        return named
    if confident and named is not None and not keys:
        return named
    if len(leads) == 1:
        return next(iter(leads))
    if LeadDomain.UMRAH.value in leads:
        return LeadDomain.UMRAH.value
    if not keys:
        return LeadDomain.UMRAH.value
    return named


def _umrah_sub_type(
    *,
    keys: frozenset[str],
    custom_only: frozenset[str],
    classification: IntentClassification,
    current_sub: str | None,
) -> str:
    if current_sub == UmrahSubType.CUSTOM.value:
        return UmrahSubType.CUSTOM.value
    if classification.sub_type == UmrahSubType.CUSTOM.value:
        return UmrahSubType.CUSTOM.value
    if custom_only & CUSTOM_FIELDS:
        return UmrahSubType.CUSTOM.value
    if classification.sub_type == UmrahSubType.CATALOG.value:
        return UmrahSubType.CATALOG.value
    return UmrahSubType.CATALOG.value


def _compatible(
    definitions: tuple[WorkflowDefinition, ...] | list[WorkflowDefinition],
    keys: frozenset[str],
) -> list[WorkflowDefinition]:
    if not keys:
        return list(definitions)
    matching = [
        item for item in definitions if keys <= item.collectible_fields()
    ]
    if matching:
        return matching
    return list(definitions)


def _definition(
    definitions: tuple[WorkflowDefinition, ...] | list[WorkflowDefinition],
    lead_type: str,
    sub_type: str | None,
) -> WorkflowDefinition | None:
    return next(
        (
            item
            for item in definitions
            if item.lead_type == lead_type and item.sub_type == sub_type
        ),
        None,
    )


def _present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str) and not value.strip():
        return False
    return True

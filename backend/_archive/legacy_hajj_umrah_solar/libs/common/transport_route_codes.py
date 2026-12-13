"""Canonical transport route codes and normalization helpers.

Catalog transport rates use short codes such as ``JED_MAK``. The lead query
UI and legacy calculator constants may use longer aliases; normalize before
matching rates or persisting selections.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

# Canonical codes aligned with the transport catalog admin UI.
CANONICAL_TRANSPORT_ROUTE_CODES: frozenset[str] = frozenset(
    {
        "JED_MAK",
        "JED_MED",
        "MAK_JED",
        "MAK_MED",
        "MED_MAK",
        "MED_AIR",
        "AIR_MED",
        "AIR_JED",
    }
)

ROUTE_CODE_LABELS: dict[str, str] = {
    "JED_MAK": "Jeddah Airport → Makkah",
    "JED_MED": "Jeddah Airport → Madinah",
    "MAK_JED": "Makkah → Jeddah Airport",
    "MAK_MED": "Makkah → Madinah",
    "MED_MAK": "Madinah → Makkah",
    "MED_AIR": "Madinah → Airport",
    "AIR_MED": "Airport → Madinah",
    "AIR_JED": "Madinah Airport → Jeddah",
}

ROUTE_CODE_ALIASES: dict[str, str] = {
    # Hyphen variants from OpenAPI examples / manual entry
    "JED-MAK": "JED_MAK",
    "JED-MED": "JED_MED",
    "MAK-JED": "MAK_JED",
    "MAK-MED": "MAK_MED",
    "MED-MAK": "MED_MAK",
    "MED-AIR": "MED_AIR",
    "AIR-MED": "AIR_MED",
    "AIR-JED": "AIR_JED",
    # Long-form legacy calculator / travel-query codes
    "JEDDAH_MAKKAH": "JED_MAK",
    "JEDDAH_MADINAH": "JED_MED",
    "JEDDAH_MEDINAH": "JED_MED",
    "MAKKAH_JEDDAH": "MAK_JED",
    "MAKKAH_MADINAH": "MAK_MED",
    "MAKKAH_MEDINAH": "MAK_MED",
    "MADINAH_MAKKAH": "MED_MAK",
    "MADINAH_MEDINAH": "MED_MAK",
    "MADINAH_AIRPORT": "MED_AIR",
    "AIRPORT_MADINAH": "AIR_MED",
    "MADINAH_AIRPORT_JEDDAH": "AIR_JED",
    "MEDINAH_AIRPORT_JEDDAH": "AIR_JED",
    "AIRPORT_JEDDAH": "AIR_JED",
}

# Default itinerary bundles when no explicit routes are stored.
JEDDAH_ARRIVAL_ROUTE_CODES: tuple[str, ...] = ("JED_MAK", "MAK_MED", "MED_AIR")
MADINAH_ARRIVAL_ROUTE_CODES: tuple[str, ...] = ("AIR_MED", "MED_MAK", "MAK_JED")


def normalize_route_code(code: str) -> str:
    """Return the canonical route code for matching and persistence."""
    cleaned = str(code).strip().upper().replace("-", "_").replace(" ", "_")
    if not cleaned:
        return cleaned
    return ROUTE_CODE_ALIASES.get(cleaned, cleaned)


def normalize_route_codes(codes: Sequence[str]) -> list[str]:
    """Normalize and deduplicate route codes while preserving order."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in codes:
        code = normalize_route_code(raw)
        if not code or code in seen:
            continue
        seen.add(code)
        normalized.append(code)
    return normalized


# Route-selection transport types stored on calculation requests / travel queries.
ROUTE_SELECTION_PRIVATE = "private"
ROUTE_SELECTION_SHARING = "sharing"
ROUTE_SELECTION_MINISTRY = "ministry"

ROUTE_SELECTION_TRANSPORT_TYPES: frozenset[str] = frozenset(
    {
        ROUTE_SELECTION_PRIVATE,
        ROUTE_SELECTION_SHARING,
        ROUTE_SELECTION_MINISTRY,
    }
)

_SELECTION_TYPE_ALIASES: dict[str, str] = {
    "ministry_approved": ROUTE_SELECTION_MINISTRY,
    "ministry": ROUTE_SELECTION_MINISTRY,
    "shared": ROUTE_SELECTION_SHARING,
    "sharing": ROUTE_SELECTION_SHARING,
    "private": ROUTE_SELECTION_PRIVATE,
}

_CATALOG_TYPE_BY_SELECTION: dict[str, str] = {
    ROUTE_SELECTION_PRIVATE: "private",
    ROUTE_SELECTION_SHARING: "sharing",
    ROUTE_SELECTION_MINISTRY: "ministry_approved",
}


def normalize_route_selection_type(value: Any) -> str:
    """Normalize a per-route transport type onto private / sharing / ministry."""
    if value is None:
        raise ValueError("transport_type is required for each selected route.")
    raw = value.value if hasattr(value, "value") else value
    cleaned = str(raw).strip().lower()
    mapped = _SELECTION_TYPE_ALIASES.get(cleaned)
    if mapped is None:
        raise ValueError(f"Unsupported route transport_type: {value!r}.")
    return mapped


def catalog_transport_type_for_selection(selection_type: str) -> str:
    """Map a route-selection type onto catalog ``transport_rates.transport_type``."""
    normalized = normalize_route_selection_type(selection_type)
    return _CATALOG_TYPE_BY_SELECTION[normalized]


def _parse_optional_uuid(value: Any) -> Optional[str]:
    """Return a UUID string or None from a selection vehicle id."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return str(UUID(text))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid vehicle_catalog_id: {value!r}.") from exc


def normalize_transport_route_selections(raw: Sequence[Any]) -> list[dict[str, Any]]:
    """Normalize per-route type/vehicle selections and drop duplicate routes."""
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, Mapping):
            route_raw = item.get("route_code")
            type_raw = item.get("transport_type")
            vehicle_raw = item.get("vehicle_catalog_id")
        else:
            route_raw = getattr(item, "route_code", None)
            type_raw = getattr(item, "transport_type", None)
            vehicle_raw = getattr(item, "vehicle_catalog_id", None)
        route_code = normalize_route_code(str(route_raw or ""))
        if not route_code or route_code in seen:
            continue
        seen.add(route_code)
        normalized.append(
            {
                "route_code": route_code,
                "transport_type": normalize_route_selection_type(type_raw),
                "vehicle_catalog_id": _parse_optional_uuid(vehicle_raw),
            }
        )
    return normalized


def route_codes_from_selections(selections: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return route codes in selection order."""
    return [str(item["route_code"]) for item in selections if item.get("route_code")]


def package_transport_type_from_selections(
    selections: Sequence[Mapping[str, Any]],
) -> str:
    """Coarse package-level type: ministry only when every route is ministry."""
    types = {
        normalize_route_selection_type(item.get("transport_type"))
        for item in selections
        if item.get("transport_type") is not None
    }
    if types == {ROUTE_SELECTION_MINISTRY}:
        return ROUTE_SELECTION_MINISTRY
    return ROUTE_SELECTION_PRIVATE

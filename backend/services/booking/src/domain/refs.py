"""Reference tables shared by the booking API, the wizard config and the site.

Two JSON documents live beside this module and are the single source of the
booking vocabulary:

* ``booking.json`` — sectors, professions, page presets and the wizard's diary
  shell. The API needs it to turn a profession slug into the ``sector`` and
  ``role`` a lead is filed under, and to reject a profession it does not own.
* ``booking_form.json`` — the questionnaire, read by ``questionnaire.py``.

They are owned by this service rather than by ``website/data/`` because the API
image only contains ``backend/`` (see ``backend/Dockerfile``), and a public
endpoint cannot validate against a file that is not there. The site build reads
the same two files through ``libs/sitebuild/renderer.py``, so the wizard and the
validator cannot drift apart.

Everything here is derived and cached: the documents are developer-authored and
shipped with the code, so a change needs a deploy, not a reload.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

from backend.libs.common.exceptions import ErrorCode, ValidationException

DOMAIN_DIR = Path(__file__).resolve().parent
FORM_PATH = DOMAIN_DIR / "booking_form.json"
CATALOG_PATH = DOMAIN_DIR / "booking.json"

# Fallback only: the catalogue states the zone the wizard displays slots in.
DEFAULT_TIMEZONE = "Europe/London"

# id -> (label, hint). Deliberately not in the JSON: the question set is content
# staff will keep editing, while "how the meeting happens" is a closed set that
# ``bookings.meeting_method`` and the Calendly location mapping both depend on.
MEETING_METHODS: Dict[str, Tuple[str, str]] = {
    "phone": ("Phone call", "We call the number you give us"),
    "teams": ("Microsoft Teams", "Invitation includes the Teams link"),
    "zoom": ("Zoom meeting", "Invitation includes the Zoom link"),
}

# booking.json group id -> the sector slug stored on a lead. The catalogue
# already names the sector per group; this is the fallback when it does not.
_GROUP_SECTORS = {
    "medical": "medical-gp",
    "dental": "dental",
    "opticians": "opticians",
    "pharmacists": "pharmacists",
    "sme": "sme",
    "other": "other",
}


@dataclass(frozen=True)
class Profession:
    """One selectable profession, as both the wizard and the CRM name it."""

    id: str
    label: str
    sector: str
    group: str
    section: Optional[str]

    @property
    def role(self) -> str:
        """What ``leads.role`` stores: the job title, not a system role."""
        return self.label


def _read_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        document = json.load(handle)
    if not isinstance(document, dict):
        raise RuntimeError(f"{path.name} must contain a JSON object")
    return document


@lru_cache(maxsize=1)
def booking_form() -> Dict[str, Any]:
    """The questionnaire document (read-only by convention)."""
    document = _read_json(FORM_PATH)
    if "universal" not in document or "sections" not in document:
        raise RuntimeError("booking_form.json is missing 'universal' or 'sections'")
    return document


@lru_cache(maxsize=1)
def booking_catalog() -> Dict[str, Any]:
    """The sector/profession document (read-only by convention)."""
    document = _read_json(CATALOG_PATH)
    if not isinstance(document.get("groups"), list):
        raise RuntimeError("booking.json is missing its 'groups' list")
    return document


@lru_cache(maxsize=1)
def professions() -> Dict[str, Profession]:
    """Every profession the wizard offers, keyed by its stable slug."""
    sections = booking_form().get("sections") or {}
    index: Dict[str, Profession] = {}
    for group in booking_catalog()["groups"]:
        group_id = str(group.get("id") or "")
        sector = str(group.get("sector") or _GROUP_SECTORS.get(group_id) or group_id)
        for item in group.get("professions") or []:
            profession_id = str(item.get("id") or "").strip()
            if not profession_id:
                continue
            label = str(item.get("label") or profession_id).strip()
            index[profession_id] = Profession(
                id=profession_id,
                label=label,
                sector=sector,
                group=group_id,
                # A section exists only for the professions the questionnaire
                # covers today (the medical ones); everyone else books with the
                # universal questions alone and needs no code change.
                section=profession_id if profession_id in sections else None,
            )
    return index


def profession(profession_id: Optional[str], *, field: str = "profession") -> Profession:
    """Resolve a profession slug, or reject it as an unknown option.

    Rejecting rather than coercing is the point: the slug ends up on a booking,
    a lead and a reporting query, so a tampered value must never be stored.
    """
    candidate = (profession_id or "").strip()
    found = professions().get(candidate)
    if found is None:
        raise ValidationException(
            "Choose the option that describes you from the list",
            error_code=ErrorCode.INVALID_VALUE,
            field=field,
            details={"allowed": sorted(professions().keys())},
        )
    return found


def meeting_method(method: Optional[str], *, field: str = "method") -> str:
    """Normalise and validate the meeting method."""
    candidate = (method or "").strip().lower()
    if candidate not in MEETING_METHODS:
        raise ValidationException(
            "Choose how you would like to meet",
            error_code=ErrorCode.INVALID_VALUE,
            field=field,
            details={"allowed": sorted(MEETING_METHODS)},
        )
    return candidate


def methods() -> Tuple[Mapping[str, Any], ...]:
    """The methods as a list, for the staff UI and tests."""
    return tuple({"id": key, "label": label, "hint": hint} for key, (label, hint) in MEETING_METHODS.items())


def timezone() -> str:
    """The zone the wizard displays slots in (Europe/London today)."""
    return str(booking_catalog().get("timezone") or DEFAULT_TIMEZONE)


def page_defaults() -> Dict[str, str]:
    """Page slug -> profession preselected for a visitor landing there."""
    defaults = booking_catalog().get("page_defaults") or {}
    return {str(key): str(value) for key, value in defaults.items()}


def clear_cache() -> None:
    """Drop the parsed documents; used by tests after editing a fixture."""
    booking_form.cache_clear()
    booking_catalog.cache_clear()
    professions.cache_clear()

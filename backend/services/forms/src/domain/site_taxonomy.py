"""Translate the marketing site's vocabulary into the CRM's.

Two translations live here, both applied when an enquiry is parsed:

* **Page -> role and sector.** Every sector page is written for one audience,
  so the server-rendered ``source_page`` path already answers "who is this and
  which sector are they in": someone sending the enquiry card on
  ``/sector/gp-partners/`` is a GP partner in general practice. Intake seeds
  ``leads.role`` and ``form_submissions.sector`` from ``PAGE_PROFILES`` so
  staff never reclassify a lead whose context was never in doubt.

* **Sector label -> option slug.** The contact card posts display labels
  ("Medical / GP") while the shared enquiry card posts the slugs rendered from
  ``sectors`` in the page template. Both mean the same option, and the table
  stores the slug.

Pages that ask the visitor — ``/contact/``, ``/about/``, the
``/medical-accountants/`` and ``/healthcare-accountants/`` hubs and the
cross-sector service pages such as ``/services/bookkeeping/`` — are deliberately absent:
their submitted ``sector`` is stored as sent and ``role`` stays empty, because
the page does not know it.

Keys are the page slugs ``website/data/seo.json`` declares. Sector pages are
nested under ``/sector/`` and service pages under ``/services/``, so a rendered
path resolves on its final segment: ``/sector/gp-partners/`` looks up
``gp-partners``.
"""

import re
from typing import Dict, NamedTuple, Optional


class PageProfile(NamedTuple):
    """The role and sector a page implies for anyone who submits its form."""

    # ``None`` where the page is sector-specific but covers many roles
    # (``/services/tax-returns/`` is written for medics,
    # not for one job title).
    role: Optional[str]
    sector: str


PAGE_PROFILES: Dict[str, PageProfile] = {
    # Medical / GP
    "gp-partners": PageProfile("GP Partner", "medical-gp"),
    "gp-practices": PageProfile("GP Practice", "medical-gp"),
    "primary-care-networks": PageProfile("Primary Care Network", "medical-gp"),
    "salaried-gps": PageProfile("Salaried GP", "medical-gp"),
    "accountants-for-locum-doctors": PageProfile("Locum GP", "medical-gp"),
    "accountant-for-hospital-consultants": PageProfile("Consultant", "medical-gp"),
    "private-consultants": PageProfile("Private Consultant", "medical-gp"),
    "accountants-for-trainee-doctors": PageProfile("Registrar", "medical-gp"),
    # Opticians
    "accountants-for-opticians": PageProfile("Optician", "opticians"),
    "vat-for-opticians": PageProfile("Optician", "opticians"),
    "locum-optom": PageProfile("Locum Optician", "opticians"),
    # Dental
    "dental-practices": PageProfile("Dental Practice", "dental"),
    "dental-associates": PageProfile("Dental Associates", "dental"),
    # Pharmacists
    "pharmacists": PageProfile("Pharmacist", "pharmacists"),
    "locum-pharmacist": PageProfile("Locum Pharmacist", "pharmacists"),
    # Everything else the site treats as a sector of its own
    "small-and-growing-business": PageProfile("SME", "other"),
    "property-business": PageProfile("Real Estate", "other"),
    "tax-returns": PageProfile(None, "medical-gp"),
}

# Only the label spellings need an entry; anything already a slug falls through
# lower-cased and is validated by the service's slug rule.
SECTOR_ALIASES: Dict[str, str] = {
    "medical / gp": "medical-gp",
    "medical/gp": "medical-gp",
    "medical / consultant": "medical-consultant",
    "medical/consultant": "medical-consultant",
    "medical / registrar": "medical-registrar",
    "medical/registrar": "medical-registrar",
}


def page_slug(source_page: str) -> str:
    """Reduce a site path to the slug ``seo.json`` gave the page."""
    path = (source_page or "").strip().lower()
    path = path.split("#", 1)[0].split("?", 1)[0]
    return path.strip("/")


def profile_for_page(source_page: str) -> Optional[PageProfile]:
    """Return what the page implies, or ``None`` when the form asked instead.

    Nested sector and service URLs resolve on their final segment, which is the
    key ``seo.json`` gives the page (``/sector/gp-partners/`` -> ``gp-partners``).
    """
    return PAGE_PROFILES.get(page_slug(source_page).rsplit("/", 1)[-1])


def normalise_sector(value: str) -> str:
    """Map a submitted sector label or slug to the stored option slug."""
    key = re.sub(r"\s+", " ", (value or "").strip()).lower()
    return SECTOR_ALIASES.get(key, key)

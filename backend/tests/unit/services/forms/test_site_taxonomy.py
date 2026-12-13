"""Intake derives role and sector from the page an enquiry came from."""

import pytest

from backend.services.forms.src.domain.site_taxonomy import (
    PAGE_PROFILES,
    normalise_sector,
    page_slug,
    profile_for_page,
)


@pytest.mark.parametrize(
    ("source_page", "role", "sector"),
    [
        ("/sector/gp-partners/", "GP Partner", "medical-gp"),
        ("/sector/gp-practices/", "GP Practice", "medical-gp"),
        ("/sector/primary-care-networks/", "Primary Care Network", "medical-gp"),
        ("/sector/salaried-gps/", "Salaried GP", "medical-gp"),
        ("/sector/accountants-for-locum-doctors/", "Locum GP", "medical-gp"),
        ("/sector/accountant-for-hospital-consultants/", "Consultant", "medical-gp"),
        ("/sector/private-consultants/", "Private Consultant", "medical-gp"),
        ("/sector/accountants-for-trainee-doctors/", "Registrar", "medical-gp"),
        ("/sector/accountants-for-opticians/", "Optician", "opticians"),
        ("/services/vat-for-opticians/", "Optician", "opticians"),
        ("/sector/locum-optom/", "Locum Optician", "opticians"),
        ("/sector/dental-practices/", "Dental Practice", "dental"),
        ("/sector/dental-associates/", "Dental Associates", "dental"),
        ("/sector/pharmacists/", "Pharmacist", "pharmacists"),
        ("/sector/locum-pharmacist/", "Locum Pharmacist", "pharmacists"),
        ("/sector/small-and-growing-business/", "SME", "other"),
        ("/sector/property-business/", "Real Estate", "other"),
        ("/services/tax-returns/", None, "medical-gp"),
    ],
)
def test_service_pages_seed_role_and_sector(
    source_page: str, role: str | None, sector: str
) -> None:
    profile = profile_for_page(source_page)

    assert profile is not None
    assert (profile.role, profile.sector) == (role, sector)


@pytest.mark.parametrize(
    "source_page",
    [
        "/contact/",
        "/about/",
        "/medical-accountants/",
        "/healthcare-services/",
        "/services/bookkeeping/",
        "/sectors/",
    ],
)
def test_pages_that_ask_the_visitor_keep_the_submitted_sector(source_page: str) -> None:
    assert profile_for_page(source_page) is None


def test_every_profile_stores_an_option_slug() -> None:
    assert all(
        profile.sector == normalise_sector(profile.sector)
        for profile in PAGE_PROFILES.values()
    )


@pytest.mark.parametrize(
    ("source_page", "slug"),
    [
        ("/GP-Partners/", "gp-partners"),
        ("gp-partners", "gp-partners"),
        ("/sector/gp-partners/?utm_source=nav", "sector/gp-partners"),
        ("/sector/gp-partners/#enquiry", "sector/gp-partners"),
        (
            "/sector/accountants-for-locum-doctors/?utm_source=nav",
            "sector/accountants-for-locum-doctors",
        ),
    ],
)
def test_page_slug_ignores_slashes_case_and_query(source_page: str, slug: str) -> None:
    assert page_slug(source_page) == slug


@pytest.mark.parametrize(
    ("submitted", "stored"),
    [
        ("Medical / GP", "medical-gp"),
        ("Medical/GP", "medical-gp"),
        ("Medical  /  GP", "medical-gp"),
        ("Opticians", "opticians"),
        ("medical-consultant", "medical-consultant"),
    ],
)
def test_sector_labels_normalise_to_option_slugs(submitted: str, stored: str) -> None:
    assert normalise_sector(submitted) == stored

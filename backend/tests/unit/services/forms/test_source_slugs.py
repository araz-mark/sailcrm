"""Source names become the immutable slugs stored on leads."""

import pytest

from backend.services.forms.src.services.source_service import slugify_source_name


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("Google Ads", "google_ads"),
        ("  Facebook   ads ", "facebook_ads"),
        ("SEO website", "seo_website"),
        ("Google / Meta — paid social", "google_meta_paid_social"),
    ],
)
def test_source_names_become_slugs(name: str, slug: str) -> None:
    assert slugify_source_name(name) == slug


def test_slug_is_capped_to_the_leads_source_column() -> None:
    assert len(slugify_source_name("a" * 100)) == 60


def test_slug_never_keeps_leading_or_trailing_separators() -> None:
    assert slugify_source_name("  ---  ") == ""

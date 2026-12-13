"""Stage names become the immutable slugs stored on leads."""

import pytest

from backend.services.forms.src.services.stage_service import slugify_stage_name


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("Email sent", "email_sent"),
        ("  Meeting   booked ", "meeting_booked"),
        ("Cold lead", "cold_lead"),
        ("Follow-up / call", "follow_up_call"),
        ("Won", "won"),
    ],
)
def test_stage_names_become_slugs(name: str, slug: str) -> None:
    assert slugify_stage_name(name) == slug


def test_slug_is_capped_to_the_leads_stage_column() -> None:
    assert len(slugify_stage_name("a" * 100)) == 60


def test_slug_never_keeps_leading_or_trailing_separators() -> None:
    assert slugify_stage_name("  ---  ") == ""

"""Section 53 transcript against fakes. This is the Phase 12 end-to-end test."""

from __future__ import annotations

import pytest

from backend.services.chatbot.src.domains.umrah.questions import PACKAGE_STYLE_PROMPT
from backend.services.chatbot.src.domains.umrah.questions.custom import (
    NIGHTS_EXAMPLE,
    PASSENGER_EXAMPLE,
)
from backend.services.chatbot.tests.support import Harness


@pytest.mark.asyncio
async def test_scenario_01_normal_umrah() -> None:
    """Lead type is set, fields accumulate, and the reply asks only for nights."""
    harness = Harness()
    first, _, _ = await harness.speak(
        "December mein Umrah karna hai.",
        lead_type="umrah",
        sub_type=None,
        intent="provide_information",
        reply=PACKAGE_STYLE_PROMPT,
    )
    assert first.action == "clarify"

    second, _, _ = await harness.speak(
        "Custom package chahiye.",
        lead_type="umrah",
        sub_type="custom",
        intent="provide_information",
        reply=PASSENGER_EXAMPLE,
    )
    assert second.field_names == ("adults",)

    result, outcome, qualification = await harness.speak(
        "2 adults aur aik bacha. Lahore se 15 December ko jayenge aur 28 ko wapas.",
        lead_type="umrah",
        sub_type="custom",
        intent="provide_information",
        fields={
            "adults": 2,
            "children": 1,
            "departure_city": "Lahore",
            "departure_date": "15 December 2026",
            "return_date": "28 December 2026",
        },
        reply=NIGHTS_EXAMPLE,
    )

    assert qualification.lead_type == "umrah"
    assert qualification.sub_type == "custom"
    assert qualification.fields["adults"] == 2
    assert qualification.fields["children"] == 1
    assert qualification.fields["infants"] == 0
    assert qualification.fields["departure_city"] == "Lahore"
    assert qualification.fields["departure_date"] == "2026-12-15"
    assert qualification.fields["return_date"] == "2026-12-28"
    assert result.field_names == ("makkah_nights", "madinah_nights")
    assert outcome.reply == NIGHTS_EXAMPLE
    for collected in ("adults", "children", "departure_city", "departure_date"):
        assert collected not in result.field_names

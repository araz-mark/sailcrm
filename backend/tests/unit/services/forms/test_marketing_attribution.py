"""Marketing touches become a lead source and a channel."""

import pytest

from backend.libs.attribution import (
    FACEBOOK_ADS_SOURCE,
    GMB_SOURCE,
    GOOGLE_ADS_SOURCE,
    LINKEDIN_SOURCE,
    MEDICS_MONEY_SOURCE,
    SEO_SOURCE,
    build_touch,
    classify_touch,
    parse_touch_params,
)


@pytest.mark.parametrize(
    ("touch", "slug"),
    [
        # Click identifiers are the paid truth and win over every UTM.
        ({"gclid": "abc"}, GOOGLE_ADS_SOURCE),
        ({"gbraid": "abc"}, GOOGLE_ADS_SOURCE),
        ({"wbraid": "abc"}, GOOGLE_ADS_SOURCE),
        ({"fbclid": "abc"}, FACEBOOK_ADS_SOURCE),
        # Google Ads: source=google plus a paid medium, or a campaign named
        # google when the source is missing/overridden.
        ({"utm_source": "google", "utm_medium": "cpc"}, GOOGLE_ADS_SOURCE),
        ({"utm_campaign": "google", "utm_medium": "cpc"}, GOOGLE_ADS_SOURCE),
        (
            {"utm_source": "Google", "utm_medium": "paid_search"},
            GOOGLE_ADS_SOURCE,
        ),
        # Facebook/Meta paid social.
        ({"utm_source": "facebook", "utm_medium": "paid"}, FACEBOOK_ADS_SOURCE),
        (
            {"utm_source": "facebook.com", "utm_medium": "paid_social"},
            FACEBOOK_ADS_SOURCE,
        ),
        ({"utm_source": "meta", "utm_medium": "paid"}, FACEBOOK_ADS_SOURCE),
        # Google Business Profile is organic Google, told apart by the campaign.
        (
            {
                "utm_source": "google",
                "utm_medium": "organic",
                "utm_campaign": "google_business_profile",
            },
            GMB_SOURCE,
        ),
        ({"utm_source": "gmb"}, GMB_SOURCE),
        # Organic Google traffic without the GMB campaign is SEO.
        ({"utm_source": "google", "utm_medium": "organic"}, SEO_SOURCE),
        # No UTM: the search-engine referrer is the evidence.
        ({"ref": "https://www.google.com/search?q=accountants"}, SEO_SOURCE),
        ({"ref": "https://google.co.uk/"}, SEO_SOURCE),
        ({"ref": "https://www.bing.com/search?q=accountants"}, SEO_SOURCE),
        # Sources the company already owns.
        ({"utm_source": "linkedin", "utm_medium": "paid"}, LINKEDIN_SOURCE),
        ({"utm_source": "medics_money"}, MEDICS_MONEY_SOURCE),
        # Everything else is recorded, but staff classify the lead.
        ({"utm_source": "newsletter", "utm_medium": "email"}, None),
        ({"ref": "https://www.sialaccountants.co.uk/about/"}, None),
        ({"ref": "https://www.bbc.co.uk/news"}, None),
        ({}, None),
    ],
)
def test_touch_maps_to_the_expected_lead_source(touch: dict, slug: str) -> None:
    assert classify_touch(touch).lead_source_slug == slug


@pytest.mark.parametrize(
    ("touch", "source", "channel"),
    [
        ({"gclid": "abc"}, "google", "paid"),
        ({"fbclid": "abc"}, "meta", "paid_social"),
        ({"utm_source": "google", "utm_medium": "organic"}, "google", "organic"),
        ({"ref": "https://www.google.com/"}, "google", "organic"),
        ({"ref": "https://www.bbc.co.uk/news"}, "www.bbc.co.uk", "referral"),
        ({}, "direct", "direct"),
    ],
)
def test_touch_always_lands_in_a_source_and_channel(
    touch: dict, source: str, channel: str
) -> None:
    result = classify_touch(touch)

    assert (result.source, result.channel) == (source, channel)


def test_parse_touch_params_reads_only_marketing_parameters() -> None:
    params = parse_touch_params(
        "https://site/dentists/?utm_source=google&utm_medium=cpc&gclid=g1&page=2"
    )

    assert params == {"utm_source": "google", "utm_medium": "cpc", "gclid": "g1"}


def test_landing_record_wins_over_the_page_the_form_was_filled_on() -> None:
    touch = build_touch(
        landing={
            "url": "https://site/?gclid=g1",
            "ref": "https://www.google.com/",
            "gclid": "g1",
        },
        url="https://site/dentists/",
        referrer="https://site/about/",
    )

    assert touch["gclid"] == "g1"
    assert touch["ref"] == "https://www.google.com/"


def test_page_url_supplies_parameters_when_no_landing_record_exists() -> None:
    touch = build_touch(url="https://site/?utm_source=facebook&utm_medium=paid")

    assert touch["utm_source"] == "facebook"
    assert touch["utm_medium"] == "paid"

"""Marketing touch classification, shared by tracking ingest and lead intake.

Two writers create ``tracking_marketing_touches`` rows:

* ``TrackingService`` receives the session's landing record from the collector;
* form intake, when a submission arrives before that beacon (the batch is
  flushed on an idle callback) or when the visitor filled a form on a page
  reached after the landing page.

Both call :func:`classify_touch`, so one session's touch says the same thing
whichever path wrote it. The classifier is also the only place that maps a
touch onto a ``lead_sources`` slug (``leads.source``): the catalogue itself is
staff-managed, so an unknown campaign resolves to ``None`` and staff decide.

Pure functions only — no database, no Pydantic. Callers pass the values their
own request model already validated.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Dict, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Query parameters that describe the *touch*, not the page. Stripped from a
# stored landing URL so that column stays shareable.
TOUCH_PARAMS = frozenset(
    {
        "gclid",
        "gbraid",
        "wbraid",
        "gad_source",
        "fbclid",
        "msclkid",
        "li_fat_id",
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_id",
        "utm_term",
        "utm_content",
    }
)

# Own hosts never count as a referral source. The hyphenated spelling is the
# live site (site.json -> url); the joined spelling stays because older links and
# shared documents still point at it and would otherwise read as a referral.
INTERNAL_HOSTS = frozenset(
    {
        "sial-accountants.co.uk",
        "www.sial-accountants.co.uk",
        "sialaccountants.co.uk",
        "www.sialaccountants.co.uk",
        "localhost",
        "127.0.0.1",
    }
)

# Medium tokens, collapsed into the channel buckets the reports group by.
_PAID_MEDIA = frozenset(
    {"cpc", "ppc", "paid", "paidsearch", "paid_search", "pmax", "display", "ads"}
)
_PAID_SOCIAL = frozenset({"paid_social", "paidsocial", "paid-social"})
_ORGANIC_MEDIA = frozenset({"organic", "seo"})
_EMAIL_MEDIA = frozenset({"email", "newsletter"})
_SOCIAL_MEDIA = frozenset({"social", "organic_social", "organic-social"})
_REFERRAL_MEDIA = frozenset({"referral", "affiliate"})

# Referrer hosts that mean "they found us by searching". Their visits carry no
# UTM when the search result itself was clicked, so the referrer is the only
# evidence of organic search.
_SEARCH_ENGINES = (
    ("google", ("google.",)),
    ("bing", ("bing.com",)),
    ("yahoo", ("yahoo.com", "search.yahoo")),
    ("duckduckgo", ("duckduckgo.com",)),
    ("ecosia", ("ecosia.org",)),
    ("yandex", ("yandex.",)),
)

# ``lead_sources`` slugs owned by the classifier (see Settings -> Sources).
GOOGLE_ADS_SOURCE = "google_search_ads"
FACEBOOK_ADS_SOURCE = "facebook_ads"
GMB_SOURCE = "gmb"
SEO_SOURCE = "seo"
LINKEDIN_SOURCE = "linkedin"
MEDICS_MONEY_SOURCE = "medics_money"


@dataclass(frozen=True)
class TouchClassification:
    """What one marketing touch says about the visit.

    ``source`` and ``channel`` are NOT NULL columns, so every path ends in a
    bucket; ``lead_source_slug`` is the optional suggestion for
    ``leads.source`` and is only written when that row exists.
    """

    source: str
    channel: str
    lead_source_slug: Optional[str] = None


def clean_url(value: Optional[str], *, strip_touch_params: bool = False) -> Optional[str]:
    """Trim, drop the fragment, and optionally remove marketing parameters."""
    text = (value or "").strip()
    if not text:
        return None
    text = text[:2048]
    try:
        parts = urlsplit(text)
    except ValueError:
        return text
    if not parts.scheme or not parts.netloc:
        return text
    query = parts.query
    if strip_touch_params and query:
        kept = [
            (key, val)
            for key, val in parse_qsl(query, keep_blank_values=False)
            if key.lower() not in TOUCH_PARAMS
        ]
        query = urlencode(kept)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def host_of(url: Optional[str]) -> Optional[str]:
    """Lower-case hostname of a URL, or ``None`` when it has none."""
    if not url:
        return None
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    return host.lower() if host else None


def parse_touch_params(url: Optional[str]) -> Dict[str, str]:
    """Read the marketing parameters out of a URL's query string."""
    text = (url or "").strip()
    if not text:
        return {}
    try:
        query = urlsplit(text).query
    except ValueError:
        return {}

    found: Dict[str, str] = {}
    for key, value in parse_qsl(query, keep_blank_values=False):
        lowered = key.lower()
        if lowered in TOUCH_PARAMS and lowered not in found and value:
            found[lowered] = value
    return found


def build_touch(
    *,
    landing: Optional[Mapping[str, Any]] = None,
    url: Optional[str] = None,
    referrer: Optional[str] = None,
) -> Dict[str, Any]:
    """Merge a stored landing record with the page the form was filled on.

    The landing record wins: it is the only place a click id survives the
    multi-page navigation between the ad and the service page. The posted page
    URL is the fallback for a form filled on the landing page itself, and the
    referrer is used only when the landing record carries none.
    """
    touch: Dict[str, Any] = {}
    landing_url = landing_ref = None

    if landing is not None:
        for key in TOUCH_PARAMS:
            value = _field(landing, key)
            if value:
                touch[key] = str(value)
        landing_url = _field(landing, "url")
        landing_ref = _field(landing, "ref")

    # ``setdefault``: explicit landing parameters beat ones still in the URL.
    for source_url in (url, landing_url):
        for key, value in parse_touch_params(source_url).items():
            touch.setdefault(key, value)

    touch["url"] = landing_url or url
    touch["ref"] = landing_ref or referrer
    return touch


def channel_for_medium(medium: str, source: str = "") -> str:
    """Collapse a UTM medium into the channel buckets the reports group by."""
    token = (medium or source or "").strip().lower()
    if token in _PAID_MEDIA:
        return "paid"
    if token in _PAID_SOCIAL:
        return "paid_social"
    if token in _EMAIL_MEDIA:
        return "email"
    if token in _SOCIAL_MEDIA:
        return "social"
    if token in _ORGANIC_MEDIA:
        return "organic"
    if token in _REFERRAL_MEDIA:
        return "referral"
    return "other"


def _field(source: Any, name: str) -> Any:
    """Read one key from a mapping or an attribute from a request model."""
    if isinstance(source, Mapping):
        return source.get(name)
    return getattr(source, name, None)


def _token(value: Any) -> str:
    return str(value or "").strip().lower()


def _source_family(source: str) -> str:
    """``www.facebook.com`` -> ``facebook``; ``medics_money`` stays whole."""
    token = source.strip().lower()
    if token.startswith("www."):
        token = token[4:]
    return token.split(".")[0] if "." in token else token


def _campaign_key(campaign: str) -> str:
    """``google_business_profile`` and ``Google Business Profile`` agree."""
    return re.sub(r"[^a-z0-9]+", "-", campaign.strip().lower()).strip("-")


def _is_gmb(campaign: str) -> bool:
    key = _campaign_key(campaign)
    return key in {"gmb", "google-my-business"} or "google-business-profile" in key


def _host_matches(host: str, pattern: str) -> bool:
    if pattern.endswith("."):
        return host.startswith(pattern) or f".{pattern}" in host
    return host == pattern or host.endswith(f".{pattern}")


def _search_engine(host: str) -> Optional[str]:
    for name, patterns in _SEARCH_ENGINES:
        if any(_host_matches(host, pattern) for pattern in patterns):
            return name
    return None


def _classify_campaign(source: str, medium: str, campaign: str) -> TouchClassification:
    """Map one UTM triple onto ``(source, channel, lead source slug)``."""
    family = _source_family(source)
    campaign_key = _campaign_key(campaign)

    # A Google Business Profile click is organic Google traffic, not ads, and
    # the campaign name is the only thing that distinguishes it from SEO.
    if family == "gmb" or _is_gmb(campaign):
        return TouchClassification("google", "organic", GMB_SOURCE)

    if family == "google" and medium in _ORGANIC_MEDIA:
        return TouchClassification("google", "organic", SEO_SOURCE)

    google_paid = (
        medium in _PAID_MEDIA
        and (family == "google" or "google" in campaign_key or "adwords" in campaign_key)
    )
    if google_paid:
        return TouchClassification("google", "paid", GOOGLE_ADS_SOURCE)

    facebook_paid = (
        medium in _PAID_MEDIA | _PAID_SOCIAL
        and (
            family in {"facebook", "instagram", "meta"}
            or "facebook" in campaign_key
            or "meta" in campaign_key
        )
    )
    if facebook_paid:
        return TouchClassification("meta", "paid_social", FACEBOOK_ADS_SOURCE)

    if family == "linkedin":
        return TouchClassification(
            "linkedin", channel_for_medium(medium, source), LINKEDIN_SOURCE
        )

    if family in {"medicsmoney", "medics-money"} or source in {
        "medics_money",
        "medics-money",
    }:
        return TouchClassification(
            "medics_money", channel_for_medium(medium, source), MEDICS_MONEY_SOURCE
        )

    # Unknown campaign: still record the facts, but leave the lead's source to
    # staff — the catalogue only contains sources the company named.
    return TouchClassification(
        (source or medium or campaign)[:80],
        channel_for_medium(medium, source),
        None,
    )


def classify_touch(touch: Mapping[str, Any]) -> TouchClassification:
    """Classify one touch from its marketing parameters and referrer.

    Order is deliberate: click identifiers are the paid truth and win over
    UTMs; a UTM triple outranks the referrer; a search-engine referrer means
    organic search; anything else external is a plain referral; nothing at all
    is direct.
    """
    values = {key: _token(touch.get(key)) for key in TOUCH_PARAMS}

    if values["gclid"] or values["gbraid"] or values["wbraid"] or values["gad_source"]:
        return TouchClassification("google", "paid", GOOGLE_ADS_SOURCE)
    if values["fbclid"]:
        return TouchClassification("meta", "paid_social", FACEBOOK_ADS_SOURCE)

    source = values["utm_source"]
    medium = values["utm_medium"]
    campaign = values["utm_campaign"]
    if source or medium or campaign:
        return _classify_campaign(source, medium, campaign)

    host = host_of(touch.get("ref"))
    if host and host not in INTERNAL_HOSTS:
        engine = _search_engine(host)
        if engine:
            return TouchClassification(engine, "organic", SEO_SOURCE)
        return TouchClassification(host[:80], "referral", None)

    return TouchClassification("direct", "direct", None)


def ad_platform(touch: Mapping[str, Any]) -> Optional[str]:
    """The ad platform a touch can report a conversion to, if any.

    Only click identifiers make a server-side conversion matchable, so a visit
    with UTMs but no ``gclid``/``fbclid`` schedules nothing.
    """
    if any(
        _token(touch.get(key))
        for key in ("gclid", "gbraid", "wbraid")
    ):
        return "google_ads"
    if _token(touch.get("fbclid")):
        return "meta"
    return None

"""City-level visitor location for the website lead intake.

The enquiry forms collect a name, an email and a message; nothing says where in
the country the visitor is, which is the first question staff ask on the call.
Intake resolves it once from the caller's address and stores it beside the rest
of the machine context on ``form_submissions`` (``client_city``,
``client_region``, ``client_country_code``).

Two sources, in this order:

* Cloudflare's ``CF-IPCity`` / ``CF-Region`` / ``CF-IPCountry`` headers, when the
  request arrives through the proxy. Exact, free, and already on the request.
* One HTTPS lookup against ``GEOIP_PROVIDER_URL`` (``ipapi.co`` by default; no
  key, ~1k requests/day on the free tier), cached per address so a retried POST
  or a shared office NAT costs a single call.

Nothing here may cost us an enquiry: every failure — disabled, private address,
timeout, quota, unreadable body — returns ``None`` and the submission is stored
without a location. Only the city, region and ISO country code are kept; the raw
address is never stored anywhere (``SubmissionService`` keeps a salted hash).
"""

from __future__ import annotations

import ipaddress
import time
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import unquote

import httpx

from backend.libs.common.config import GeoIPConfig, get_config
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

# Widths of the ``form_submissions.client_*`` columns the answer has to fit.
_CITY_MAX_LEN = 120
_REGION_MAX_LEN = 120
_COUNTRY_MAX_LEN = 2

# One resolution per address, reused for ``GEOIP_CACHE_TTL_SECONDS``. A module
# cache is deliberate: intake runs in one process per replica, the data is
# low-cardinality and disposable, and a Redis round trip would cost more than
# the lookup it saves.
_CACHE: Dict[str, Tuple[float, Optional["GeoLocation"]]] = {}


@dataclass(frozen=True)
class GeoLocation:
    """Where one visitor's address resolves to. Every field may be empty."""

    city: Optional[str] = None
    region: Optional[str] = None
    country_code: Optional[str] = None
    # "cloudflare" or "lookup": which source answered, so a stored NULL is
    # explainable later (proxy stripped its headers, provider throttled us).
    source: str = ""

    def describe(self) -> str:
        """One log line: ``London, England, GB``."""
        parts = (self.city, self.region, self.country_code)
        return ", ".join(part for part in parts if part) or "unknown"


def reset_cache() -> None:
    """Drop every cached answer. Tests use this; nothing else needs it."""
    _CACHE.clear()


def _clean(value: Any, max_len: int) -> Optional[str]:
    """Trim one provider/header value to something the column accepts."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:max_len] or None


def _header_text(headers: Mapping[str, str], name: str, max_len: int) -> Optional[str]:
    """A Cloudflare header value, decoded and trimmed.

    Cloudflare URL-encodes non-ASCII values (``S%C3%A3o Paulo``), so the value is
    unquoted before it is stored.
    """
    raw = headers.get(name)
    return _clean(unquote(raw), max_len) if raw else None


def _lower_headers(headers: Optional[Mapping[str, str]]) -> Dict[str, str]:
    """Case-insensitive view; HTTP headers arrive in any casing."""
    if not headers:
        return {}
    try:
        return {str(key).lower(): str(value) for key, value in headers.items()}
    except AttributeError:
        return {}


def _from_cloudflare(headers: Mapping[str, str]) -> Optional[GeoLocation]:
    """The proxy's own answer, when it sent one."""
    city = _header_text(headers, "cf-ipcity", _CITY_MAX_LEN)
    region = _header_text(headers, "cf-region", _REGION_MAX_LEN)
    country = _header_text(headers, "cf-ipcountry", _COUNTRY_MAX_LEN)
    if not (city or region or country):
        return None
    return GeoLocation(
        city=city, region=region, country_code=country, source="cloudflare"
    )


def public_ip(client_ip: Optional[str]) -> Optional[str]:
    """The caller's address, or ``None`` when it cannot be geolocated.

    Loopback, private, link-local and reserved ranges are not resolvable and are
    skipped before any network hop — local development and health probes hit the
    intake from 127.0.0.1 constantly.
    """
    candidate = (client_ip or "").strip()
    if not candidate:
        return None
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped is not None:
        # ::ffff:81.2.69.142 is an IPv4 visitor behind a dual-stack proxy.
        address = address.ipv4_mapped
    if (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    ):
        return None
    return str(address)


def _country_code(value: Any) -> Optional[str]:
    """Accept an ISO alpha-2 code only; anything else is dropped."""
    text = _clean(value, _COUNTRY_MAX_LEN)
    if text and len(text) == 2 and text.isalpha():
        return text.upper()
    return None


def _from_payload(payload: Any) -> Optional[GeoLocation]:
    """Read the city block out of a provider's JSON answer.

    Key names are read tolerantly (``region``/``region_name``,
    ``country_code``/``countryCode``) so swapping provider is a config change. An
    error object — ipapi.co answers ``{"error": true, "reason": "..."}`` for a
    throttled or unroutable address — resolves to nothing rather than to a city.
    """
    if not isinstance(payload, Mapping):
        return None
    if payload.get("error") is True or payload.get("success") is False:
        return None
    city = _clean(payload.get("city"), _CITY_MAX_LEN)
    region = _clean(
        payload.get("region") or payload.get("region_name"), _REGION_MAX_LEN
    )
    country = _country_code(
        payload.get("country_code") or payload.get("countryCode")
    )
    if not (city or region or country):
        return None
    return GeoLocation(city=city, region=region, country_code=country, source="lookup")


async def _lookup(
    ip: str,
    *,
    settings: GeoIPConfig,
    http_client: Optional[httpx.AsyncClient],
) -> Optional[GeoLocation]:
    """One HTTPS lookup. Never raises: a failure means "no location"."""
    template = (settings.provider_url or "").strip()
    if "{ip}" not in template:
        # Without the placeholder the provider would resolve *our* server.
        logger.warning(
            "geoip.misconfigured: GEOIP_PROVIDER_URL has no {ip} placeholder, "
            "visitor location is stored empty"
        )
        return None
    try:
        url = template.format(ip=ip)
    except (KeyError, IndexError, ValueError):
        # Any other brace in a hand-edited template lands here rather than
        # raising inside the intake request.
        logger.warning("geoip.misconfigured: GEOIP_PROVIDER_URL is not a usable template")
        return None

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=settings.timeout_seconds)
    try:
        response = await client.get(url)
        if response.status_code != httpx.codes.OK:
            # 429 is the usual one: the free tier's daily quota is spent. The
            # enquiry still goes through, it just has no city.
            logger.info("geoip.lookup_failed: status=%s", response.status_code)
            return None
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        logger.warning(
            "geoip.unreachable: could not resolve the visitor's city", exc_info=True
        )
        return None
    finally:
        if owns_client:
            await client.aclose()

    return _from_payload(payload)


def _remember(
    ip: str,
    location: Optional[GeoLocation],
    *,
    ttl_seconds: int,
    max_entries: int,
) -> None:
    """Cache one answer, including a negative one, and keep the cache bounded."""
    if max_entries <= 0:
        return
    if ip not in _CACHE and len(_CACHE) >= max_entries:
        # Insertion-ordered, so the oldest tenth is the cheapest to forget.
        for stale in list(_CACHE)[: max(1, max_entries // 10)]:
            _CACHE.pop(stale, None)
    _CACHE[ip] = (time.monotonic() + max(0, ttl_seconds), location)


async def resolve_client_location(
    client_ip: Optional[str],
    *,
    headers: Optional[Mapping[str, str]] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> Optional[GeoLocation]:
    """Best-effort city for one visitor. Returns ``None``; never raises.

    ``headers`` is the incoming request's header mapping, when there is one:
    a proxied request carries its answer already. ``http_client`` exists so tests
    (and a future pooled client) can inject a transport, as in
    ``libs/security/recaptcha``.
    """
    settings = get_config().geoip
    if not settings.enabled:
        return None

    proxied = _from_cloudflare(_lower_headers(headers))
    if proxied:
        return proxied

    ip = public_ip(client_ip)
    if not ip:
        return None

    cached = _CACHE.get(ip)
    if cached and cached[0] > time.monotonic():
        return cached[1]

    location = await _lookup(ip, settings=settings, http_client=http_client)
    _remember(
        ip,
        location,
        ttl_seconds=settings.cache_ttl_seconds,
        max_entries=settings.cache_max_entries,
    )
    if location:
        logger.info("geoip.resolved: %s", location.describe())
    return location


__all__ = ["GeoLocation", "public_ip", "resolve_client_location", "reset_cache"]

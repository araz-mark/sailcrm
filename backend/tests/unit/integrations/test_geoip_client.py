"""Visitor city resolution: proxy headers first, one cached lookup after.

The feature exists to make "where is this lead from" answerable, and the whole
design rests on one rule: it must never cost an enquiry. Every test here pins a
way the answer can be absent — private address, disabled switch, provider
throttled, unreadable body — and asserts that the resolver answers ``None``
instead of raising, plus the two ways it succeeds (Cloudflare headers, a JSON
lookup) and the cache that keeps a retried POST from being billed twice.
"""

from types import SimpleNamespace
from typing import Any, Dict, Optional

import httpx
import pytest

from backend.libs.integrations import geoip
from backend.libs.integrations.geoip import client as geo

# The repo runs pytest-asyncio in strict mode, so every module says so itself.
pytestmark = pytest.mark.asyncio

IP = "81.2.69.142"  # A public address; anything routable behaves the same.
URL = "https://lookup.test/{ip}/json/"


def _install(
    monkeypatch: pytest.MonkeyPatch,
    *,
    enabled: bool = True,
    provider_url: str = URL,
    ttl: int = 3600,
    max_entries: int = 16,
) -> SimpleNamespace:
    """Stand-in for ``Config`` with only what the resolver reads."""
    config = SimpleNamespace(
        geoip=SimpleNamespace(
            enabled=enabled,
            provider_url=provider_url,
            timeout_seconds=1.0,
            cache_ttl_seconds=ttl,
            cache_max_entries=max_entries,
        )
    )
    monkeypatch.setattr(geo, "get_config", lambda: config)
    geo.reset_cache()
    return config


def _http(
    payload: Any,
    calls: Optional[list] = None,
    *,
    status_code: int = 200,
) -> httpx.AsyncClient:
    """Async client whose GET stands in for the provider.

    A payload that is an ``Exception`` is raised instead of answered, which is
    how a timeout or a dropped connection reaches the resolver.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        if isinstance(payload, Exception):
            raise payload
        return httpx.Response(status_code, json=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def _resolve(
    payload: Any = None,
    *,
    client_ip: Optional[str] = IP,
    headers: Optional[Dict[str, str]] = None,
    calls: Optional[list] = None,
    status_code: int = 200,
):
    async with _http(payload, calls, status_code=status_code) as http:
        return await geo.resolve_client_location(
            client_ip, headers=headers, http_client=http
        )


async def test_package_exports_the_resolver() -> None:
    assert geoip.resolve_client_location is geo.resolve_client_location


async def test_cloudflare_headers_win_without_a_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch)
    calls: list = []

    location = await _resolve(
        {"city": "Ignored"},
        headers={
            # Real headers arrive in any casing, and Cloudflare URL-encodes.
            "CF-IPCity": "M%C3%BCnchen",
            "cf-region": "Bavaria",
            "cf-ipcountry": "de",
        },
        calls=calls,
    )

    assert location is not None
    assert (location.city, location.region, location.country_code) == (
        "München",
        "Bavaria",
        "de",
    )
    assert location.source == "cloudflare"
    assert calls == [], "a proxied request must not cost a lookup"


async def test_lookup_answers_city_region_and_country(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch)
    calls: list = []

    location = await _resolve(
        {
            "ip": IP,
            "city": "Manchester",
            "region": "England",
            "country_code": "gb",
            "country_name": "United Kingdom",
        },
        calls=calls,
    )

    assert location is not None
    assert (location.city, location.region, location.country_code) == (
        "Manchester",
        "England",
        "GB",
    )
    assert location.source == "lookup"
    assert location.describe() == "Manchester, England, GB"
    # The address is the provider's argument, and it is the visitor's.
    assert str(calls[0].url) == URL.format(ip=IP)


async def test_region_name_alias_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Swapping provider is a config change, so the alias keys are parsed."""
    _install(monkeypatch)

    location = await _resolve({"city": "Leeds", "region_name": "West Yorkshire"})

    assert location is not None
    assert location.region == "West Yorkshire"


@pytest.mark.parametrize(
    "address",
    [None, "", "not-an-ip", "127.0.0.1", "10.1.2.3", "192.168.0.10", "::1", "fe80::1"],
)
async def test_private_or_unusable_address_is_never_looked_up(
    monkeypatch: pytest.MonkeyPatch, address: Optional[str]
) -> None:
    _install(monkeypatch)
    calls: list = []

    location = await _resolve({"city": "Anywhere"}, client_ip=address, calls=calls)

    assert location is None
    assert calls == []


async def test_ipv4_mapped_address_is_normalised(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dual-stack proxies report ::ffff:<public v4>; the provider wants the v4."""
    _install(monkeypatch)
    calls: list = []

    location = await _resolve(
        {"city": "Bristol"}, client_ip=f"::ffff:{IP}", calls=calls
    )

    assert location is not None
    assert str(calls[0].url) == URL.format(ip=IP)


async def test_disabled_switch_makes_no_call(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, enabled=False)
    calls: list = []

    assert await _resolve({"city": "Leeds"}, calls=calls) is None
    assert calls == []


async def test_provider_url_without_placeholder_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A template with no {ip} would resolve our own server, so it is skipped."""
    _install(monkeypatch, provider_url="https://lookup.test/json/")
    calls: list = []

    assert await _resolve({"city": "Leeds"}, calls=calls) is None
    assert calls == []


async def test_provider_error_body_is_not_a_city(monkeypatch: pytest.MonkeyPatch) -> None:
    """ipapi.co answers {"error": true} for a throttled or unroutable address."""
    _install(monkeypatch)

    assert await _resolve({"error": True, "reason": "RateLimited"}) is None


async def test_throttled_status_stores_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch)

    assert await _resolve({"city": "Leeds"}, status_code=429) is None


async def test_unreachable_provider_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch)

    assert await _resolve(httpx.ConnectTimeout("provider down")) is None


async def test_non_object_body_stores_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch)

    assert await _resolve(["Leeds"]) is None


async def test_answer_is_cached_per_address(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch)
    calls: list = []

    first = await _resolve({"city": "Leeds"}, calls=calls)
    second = await _resolve({"city": "Leeds"}, calls=calls)

    assert first == second
    assert len(calls) == 1, "a retried enquiry must not be billed twice"


async def test_negative_answer_is_cached_too(monkeypatch: pytest.MonkeyPatch) -> None:
    """A throttled provider must not be retried on every submission."""
    _install(monkeypatch)
    calls: list = []

    assert await _resolve({"error": True}, calls=calls) is None
    assert await _resolve({"city": "Leeds"}, calls=calls) is None
    assert len(calls) == 1


async def test_expired_cache_is_refreshed(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, ttl=0)
    calls: list = []

    await _resolve({"city": "Leeds"}, calls=calls)
    await _resolve({"city": "Leeds"}, calls=calls)

    assert len(calls) == 2


async def test_cache_stays_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, max_entries=4)

    for octet in range(10, 20):
        await _resolve({"city": "Leeds"}, client_ip=f"81.2.69.{octet}")

    assert len(geo._CACHE) <= 4

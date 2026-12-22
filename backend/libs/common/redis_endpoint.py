"""One place that decides where Redis lives and whether the link is TLS.

redis-py chooses its TLS connection class from the *URL scheme*, not from an
``ssl=True`` flag: ``rediss://`` builds ``SSLConnection`` (which accepts
``ssl_cert_reqs``), while ``redis://`` builds the plain ``Connection``, whose
``AbstractConnection.__init__`` has no ``ssl_*`` parameter at all. Passing
``ssl_cert_reqs`` next to a ``redis://`` URL therefore raises
``AbstractConnection.__init__() got an unexpected keyword argument
'ssl_cert_reqs'`` — and it raises on the first *command*, not at import, so
every consumer falls back silently: the dashboard cache reads the database,
the rate limiter counts in memory, and realtime pub/sub never delivers an
event. The only trace is one warning line per consumer.

The rule enforced here: TLS is expressed in the scheme first, and the TLS
kwargs are added only when the scheme is a TLS one. The common trap — Upstash's
``redis://`` endpoint pasted next to ``REDIS_SSL=true`` — is upgraded to
``rediss://`` instead of being handed to the plain connection class.

A second trap lives here too: Upstash's TCP port 6379 requires TLS, so a
``REDIS_HOST=...upstash.io`` pasted without ``REDIS_SSL=true`` opens a plaintext
socket that the server closes straight away ("Connection closed by server.") —
the realtime subscriber loops on that error while cache and rate limiting fall
back silently. TLS-only managed hosts are therefore recognised by hostname and
upgraded even when the flag is missing.
"""

from __future__ import annotations

from typing import Any, Dict
from urllib.parse import urlsplit, urlunsplit

# The schemes whose connection class negotiates TLS.
_TLS_SCHEMES = frozenset({"rediss"})

# Managed Redis endpoints whose TCP port only speaks TLS. A plaintext connection
# is accepted at the socket level and then closed by the server, so the failure
# looks like a network blip rather than a missing flag.
_TLS_ONLY_HOST_SUFFIXES = (".upstash.io",)


def _scheme(url: str) -> str:
    return urlsplit(url).scheme.lower()


def _is_tls_only_host(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host.endswith(suffix) for suffix in _TLS_ONLY_HOST_SUFFIXES)


def uses_tls(redis_config: Any) -> bool:
    """Whether this endpoint must ride TLS (flag, scheme or managed host says so)."""
    url = str(getattr(redis_config, "redis_url", "") or "").strip()
    return (
        bool(getattr(redis_config, "ssl", False))
        or _scheme(url) in _TLS_SCHEMES
        or _is_tls_only_host(url)
    )


def endpoint_url(redis_config: Any) -> str:
    """The URL to hand to ``redis.from_url``, with the scheme matching TLS.

    ``RedisConfig.redis_url`` already composes ``rediss://`` when only
    host/port are configured; this covers the other case, an explicit
    ``REDIS_URL`` whose scheme disagrees with ``REDIS_SSL``.
    """
    url = str(getattr(redis_config, "redis_url", "") or "").strip()
    if not url or not uses_tls(redis_config) or _scheme(url) in _TLS_SCHEMES:
        return url

    parts = urlsplit(url)
    return urlunsplit(
        ("rediss", parts.netloc, parts.path, parts.query, parts.fragment)
    )


def connection_kwargs(
    redis_config: Any, *, decode_responses: bool = True
) -> Dict[str, Any]:
    """Keyword arguments the connection class selected by :func:`endpoint_url` accepts."""
    kwargs: Dict[str, Any] = {
        "encoding": "utf-8",
        "decode_responses": decode_responses,
    }
    if uses_tls(redis_config):
        # "none" | "optional" | "required"; SSLConnection maps these onto the
        # ssl module's verify modes, so a self-signed chain can still be used.
        requirement = str(
            getattr(redis_config, "ssl_cert_reqs", "") or "required"
        ).strip().lower()
        kwargs["ssl_cert_reqs"] = requirement
    return kwargs

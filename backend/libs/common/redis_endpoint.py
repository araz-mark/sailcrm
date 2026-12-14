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
"""

from __future__ import annotations

from typing import Any, Dict
from urllib.parse import urlsplit, urlunsplit

# The schemes whose connection class negotiates TLS.
_TLS_SCHEMES = frozenset({"rediss"})


def _scheme(url: str) -> str:
    return urlsplit(url).scheme.lower()


def uses_tls(redis_config: Any) -> bool:
    """Whether this endpoint must ride TLS (either the flag or the scheme says so)."""
    url = str(getattr(redis_config, "redis_url", "") or "").strip()
    return bool(getattr(redis_config, "ssl", False)) or _scheme(url) in _TLS_SCHEMES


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

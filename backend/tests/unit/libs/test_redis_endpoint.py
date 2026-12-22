"""TLS belongs in the URL scheme, never in a kwarg the connection class rejects.

Regression: ``REDIS_SSL=true`` beside a ``redis://`` URL made every consumer
pass ``ssl_cert_reqs`` to redis-py's plain ``Connection``, which has no such
parameter. That raised
``AbstractConnection.__init__() got an unexpected keyword argument
'ssl_cert_reqs'`` on the first command — so the dashboard cache read the
database, the rate limiter counted in memory and realtime pub/sub never
delivered an event, all three falling back silently.
"""

from types import SimpleNamespace

import pytest

from backend.libs.common.redis_endpoint import (
    connection_kwargs,
    endpoint_url,
    uses_tls,
)


def _config(url: str, ssl: bool, cert_reqs: str = "none") -> SimpleNamespace:
    """The sliver of ``RedisConfig`` these helpers read."""
    return SimpleNamespace(redis_url=url, ssl=ssl, ssl_cert_reqs=cert_reqs)


def test_upstash_host_requires_tls_even_with_flag_unset() -> None:
    # Upstash port 6379 closes plaintext sockets, so the host alone selects TLS.
    cfg = _config("redis://default:pw@eager-weevil.upstash.io:6379/0", False)

    assert uses_tls(cfg) is True
    assert endpoint_url(cfg) == "rediss://default:pw@eager-weevil.upstash.io:6379/0"
    assert connection_kwargs(cfg)["ssl_cert_reqs"] == "none"


def test_plain_scheme_is_upgraded_when_ssl_is_on() -> None:
    cfg = _config("redis://default:pw@db.upstash.io:6379/0", True)

    assert uses_tls(cfg) is True
    assert endpoint_url(cfg) == "rediss://default:pw@db.upstash.io:6379/0"
    assert connection_kwargs(cfg)["ssl_cert_reqs"] == "none"


def test_tls_scheme_alone_enables_the_tls_kwarg() -> None:
    # A pasted ``rediss://`` URL with REDIS_SSL unset must still verify.
    cfg = _config("rediss://default:pw@db.upstash.io:6379/0", False)

    assert uses_tls(cfg) is True
    assert endpoint_url(cfg).startswith("rediss://")
    assert connection_kwargs(cfg)["ssl_cert_reqs"] == "none"


def test_plain_endpoint_keeps_the_plain_connection_class() -> None:
    cfg = _config("redis://redis:6379/0", False)

    assert uses_tls(cfg) is False
    assert endpoint_url(cfg) == "redis://redis:6379/0"
    assert "ssl_cert_reqs" not in connection_kwargs(cfg)


def test_decode_responses_is_a_caller_choice() -> None:
    # The rate limiter reads raw Lua results, everyone else reads text.
    assert connection_kwargs(_config("redis://redis:6379/0", False), decode_responses=False)[
        "decode_responses"
    ] is False


def test_resolved_client_builds_without_a_type_error() -> None:
    """The end-to-end assertion: the kwargs fit the class the URL selects."""
    redis_async = pytest.importorskip("redis.asyncio")
    cfg = _config("redis://default:pw@db.upstash.io:6379/0", True)

    client = redis_async.from_url(endpoint_url(cfg), **connection_kwargs(cfg))
    assert client.connection_pool.connection_class.__name__ == "SSLConnection"
    # Constructing the connection is what raised in production.
    assert client.connection_pool.make_connection() is not None

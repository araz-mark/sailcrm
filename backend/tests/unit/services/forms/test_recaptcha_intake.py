"""Website intake scores reCAPTCHA without ever refusing the visitor.

The marketing site posts every form to ``POST /api/v1/public/leads`` and the
score is computed here, on the server. Two things are worth pinning down:

* ``assess`` returns a verdict and never raises, because the alternative —
  refusing an enquiry — costs more than filing one spam-labelled lead. A token
  Google never saw (script blocked, verifier down, no secret) is *unscored*,
  which is different from *failed*. The policy that folds the verdict into the
  honeypot and the fill timer is covered by ``test_intake_spam_policy``.

``verify`` (the booking confirm) keeps its stricter behaviour, so one test
covers each of its two refusals to make sure this change did not loosen it.
"""

from types import SimpleNamespace
from typing import Any, List, Optional

import httpx
import pytest

from backend.libs.common.exceptions import BusinessLogicException
from backend.libs.security import recaptcha

# The repo runs pytest-asyncio in strict mode, so every module says so itself
# (see the availability-cache tests for the same line).
pytestmark = pytest.mark.asyncio

FORM_KEYS = frozenset({"free_consultation", "enquiry_card", "contact_enquiry"})


def _config(
    *,
    secret: Optional[str] = "server-secret",
    score_min: float = 0.5,
    development: bool = False,
) -> SimpleNamespace:
    """Stand-in for ``Config`` with only what the verifier reads."""
    return SimpleNamespace(
        recaptcha=SimpleNamespace(
            secret_key=secret,
            score_min=score_min,
            verify_url="https://verify.test/siteverify",
            timeout_seconds=1.0,
            is_configured=bool(secret),
        ),
        is_development=lambda: development,
    )


def _install(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> SimpleNamespace:
    config = _config(**kwargs)
    monkeypatch.setattr(recaptcha, "get_config", lambda: config)
    return config


def _http(payload: Any, calls: Optional[List[httpx.Request]] = None) -> httpx.AsyncClient:
    """Async client whose siteverify stands in for Google.

    A payload that is an ``Exception`` is raised instead of answered, which is
    how a timeout or a dropped connection reaches the verifier.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        if isinstance(payload, Exception):
            raise payload
        return httpx.Response(200, json=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def _assess(payload: Any, *, token: Optional[str] = "tok", **kwargs: Any):
    async with _http(payload, kwargs.pop("calls", None)) as client:
        return await recaptcha.assess(
            token,
            allowed_actions=FORM_KEYS,
            http_client=client,
            **kwargs,
        )


async def test_a_good_score_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch)

    verdict = await _assess({"success": True, "score": 0.9, "action": "enquiry_card"})

    assert verdict.verified is True
    assert verdict.score == 0.9
    assert verdict.reason == "verified"


async def test_a_low_score_is_rejected_and_keeps_the_score(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch)

    verdict = await _assess({"success": True, "score": 0.1, "action": "contact_enquiry"})

    assert verdict.verified is False
    assert verdict.score == 0.1
    assert verdict.reason == "low-score"
    # Not "unavailable": the score is real evidence, so the service files it.
    assert verdict.unavailable is False


async def test_a_token_minted_for_another_form_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch)

    verdict = await _assess({"success": True, "score": 0.9, "action": "booking_request"})

    assert verdict.verified is False
    assert verdict.reason == "action-mismatch"


async def test_a_missing_token_is_unscored_not_spam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch)
    calls: List[httpx.Request] = []

    verdict = await _assess({"success": True, "score": 0.9}, token="", calls=calls)

    assert verdict.verified is False
    assert verdict.unavailable is True
    assert verdict.reason == "missing-token"
    # Nothing to ask Google about, so no request is spent.
    assert calls == []


async def test_google_refusing_the_token_names_the_error_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch)

    verdict = await _assess(
        {"success": False, "error-codes": ["timeout-or-duplicate"]}
    )

    assert verdict.verified is False
    assert verdict.reason == "timeout-or-duplicate"


async def test_an_unreachable_verifier_leaves_the_enquiry_unscored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch)

    verdict = await _assess(httpx.ConnectError("boom"))

    assert verdict.verified is False
    assert verdict.unavailable is True
    assert verdict.reason == "verifier-unreachable"


async def test_a_non_object_answer_leaves_the_enquiry_unscored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch)

    verdict = await _assess(["not", "an", "object"])

    assert verdict.unavailable is True


async def test_a_success_without_a_score_is_unscored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch)

    verdict = await _assess({"success": True, "action": "free_consultation"})

    assert verdict.verified is False
    assert verdict.unavailable is True
    assert verdict.reason == "missing-score"


@pytest.mark.parametrize("development", [True, False])
async def test_no_secret_stores_the_enquiry_unscored(
    monkeypatch: pytest.MonkeyPatch, development: bool
) -> None:
    _install(monkeypatch, secret=None, development=development)

    verdict = await _assess({"success": True, "score": 0.9})

    assert verdict.verified is True
    assert verdict.skipped is True
    assert verdict.reason == "not-configured"


async def test_the_booking_confirm_still_refuses_without_a_secret_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, secret=None, development=False)

    with pytest.raises(BusinessLogicException) as raised:
        await recaptcha.verify("tok")

    assert raised.value.http_status == 503


async def test_the_booking_confirm_still_refuses_when_google_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch)

    async with _http(httpx.ReadTimeout("slow")) as client:
        with pytest.raises(BusinessLogicException):
            await recaptcha.verify("tok", http_client=client)


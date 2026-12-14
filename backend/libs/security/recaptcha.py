"""reCAPTCHA v3 verdict, checked server-side.

Two public writes are scored here: the booking confirm and the marketing-site
lead intake. Both are reached from a static page, so the score is checked on the
server rather than delegated to a form vendor (BookCallStrategy.md §6.1 step 3,
decision D10; the forms intake has no vendor at all).

A v3 token is single-use and is verified exactly once, by us. Google can also
answer ``success: true`` with a missing or low score, so both the threshold and
the action name are checked.

The two surfaces answer a low score differently, which is why there are two
entry points:

* ``verify`` — the booking confirm. A booking creates a real calendar event and
  notifies a person, so a token that fails is refused. Not configured in
  development logs ``recaptcha.disabled`` and continues; not configured in
  production, or Google unreachable, answers ``503 BOOKING_UNAVAILABLE`` with
  ``Retry-After``. A booking we cannot vet is worse than a booking we lose, and
  the site still offers the public Calendly link.
* ``assess`` — the lead intake. Losing a genuine enquiry costs more than filing
  one spam-labelled lead, so nothing here refuses the request: the verdict is
  returned and ``SubmissionService`` folds a failed score into the same spam
  signal the honeypot already uses (stored, recoverable, still a success page).
  A submission with no token, no configured secret or an unreachable verifier
  is *unscored*, not spam.

Nothing here logs the token, the secret or Google's full response.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

import httpx

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import BusinessLogicException, ErrorCode
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

# Returned when the calendar or the verifier cannot be reached: the visitor is
# asked to wait rather than shown a dead end.
RETRY_AFTER_SECONDS = "60"

# Google error-codes that describe our own configuration, not the visitor's
# token. They mean the secret and the page's site key do not belong together.
_SECRET_ERROR_CODES = frozenset(
    {"invalid-input-secret", "missing-input-secret", "invalid-keys"}
)


@dataclass(frozen=True)
class RecaptchaVerdict:
    """The outcome of one verification attempt."""

    verified: bool
    # True when no secret is configured and development allows through.
    skipped: bool = False
    # True when no verdict exists at all: Google could not be asked (timeout,
    # proxy, bad body), there was no score in the answer, or there was no token
    # to ask about. ``assess`` returns this instead of raising; the intake
    # treats it as *unscored*. ``verify`` raises a 503 for the same reasons.
    unavailable: bool = False
    # v3 score, 0.0-1.0, when Google returned one.
    score: Optional[float] = None
    action: Optional[str] = None
    # The host Google says the token was solved on. Stored with the verdict so a
    # lead filed as spam can be explained (or a stolen token spotted) later.
    hostname: Optional[str] = None
    # Short, loggable reason: "low-score", "action-mismatch", "missing-token", …
    reason: str = ""

    def details(self) -> Dict[str, Any]:
        """The non-secret facts, for the 400 envelope and the logs."""
        payload: Dict[str, Any] = {"reason": self.reason}
        if self.score is not None:
            payload["score"] = self.score
        if self.action:
            payload["action"] = self.action
        if self.hostname:
            payload["hostname"] = self.hostname
        return payload


class _VerifierUnreachable(Exception):
    """Google could not be asked; the caller decides whether that is fatal."""


def _unavailable(message: str) -> BusinessLogicException:
    return BusinessLogicException(
        message,
        error_code=ErrorCode.BOOKING_UNAVAILABLE,
        http_status=503,
        headers={"Retry-After": RETRY_AFTER_SECONDS},
    )


async def _siteverify(
    token: str,
    *,
    client_ip: Optional[str],
    http_client: Optional[httpx.AsyncClient],
) -> Dict[str, Any]:
    """Ask Google about one token and return the raw object.

    Raises ``_VerifierUnreachable`` rather than a platform exception so both
    callers can turn a network problem into their own answer: a 503 for a
    booking, an *unscored* verdict for an enquiry.
    """
    settings = get_config().recaptcha

    form: Dict[str, str] = {"secret": settings.secret_key or "", "response": token}
    if client_ip:
        form["remoteip"] = client_ip

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=settings.timeout_seconds)
    try:
        response = await client.post(settings.verify_url, data=form)
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        # Timeout, connection reset, or a non-JSON body from a proxy.
        logger.warning("recaptcha.unreachable: could not verify the token", exc_info=True)
        raise _VerifierUnreachable("siteverify failed")
    finally:
        if owns_client:
            await client.aclose()

    if not isinstance(payload, dict):
        logger.warning("recaptcha.unexpected_payload: verifier answered a non-object body")
        raise _VerifierUnreachable("siteverify answered a non-object body")

    return payload


def _rejected(payload: Dict[str, Any]) -> Optional[RecaptchaVerdict]:
    """The verdict for a token Google itself refused, or ``None``.

    A reused, expired or malformed token is answered with ``success: false``
    and belongs to the visitor, not to us: the caller turns it into a reload
    prompt (booking) or a spam signal (intake).
    """
    if payload.get("success"):
        return None
    codes = payload.get("error-codes") or []
    return RecaptchaVerdict(
        verified=False,
        reason=",".join(str(code) for code in codes) or "rejected",
    )


def _answer(
    payload: Dict[str, Any],
) -> tuple[Optional[float], Optional[str], Optional[str]]:
    """Read the v3 score, action and host from a successful siteverify answer."""
    score_value = payload.get("score")
    score = float(score_value) if isinstance(score_value, (int, float)) else None
    action = payload.get("action") or None
    hostname = payload.get("hostname") or None
    return score, action, hostname


async def verify(
    token: Optional[str],
    *,
    client_ip: Optional[str] = None,
    expected_action: Optional[str] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> RecaptchaVerdict:
    """Verify one v3 token and return a verdict, or raise on a hard refusal.

    The booking confirm's entry point: an unverifiable token is refused rather
    than accepted, because the write creates a calendar event.

    ``http_client`` exists so tests (and a future connection pool) can inject a
    transport without patching the module. The client is closed here when we
    created it, because a verify happens once per booking.
    """
    settings = get_config().recaptcha

    if not settings.is_configured:
        if get_config().is_development():
            logger.warning(
                "recaptcha.disabled: no RECAPTCHA_SECRET_KEY, booking confirm continues unverified"
            )
            return RecaptchaVerdict(verified=True, skipped=True, reason="not-configured")
        logger.error("recaptcha.missing_secret: refusing a booking with no way to verify it")
        raise _unavailable("Online booking is temporarily unavailable. Please call us instead.")

    candidate = (token or "").strip()
    if not candidate:
        logger.warning("recaptcha.missing_token: confirm arrived without a token")
        return RecaptchaVerdict(verified=False, reason="missing-token")

    try:
        payload = await _siteverify(
            candidate, client_ip=client_ip, http_client=http_client
        )
    except _VerifierUnreachable:
        raise _unavailable("Online booking is temporarily unavailable. Please try again shortly.")

    rejected = _rejected(payload)
    if rejected:
        codes = {code.strip() for code in rejected.reason.split(",") if code.strip()}
        if codes & _SECRET_ERROR_CODES:
            # Google refused OUR credentials, not the visitor's token: the secret
            # does not belong to the site key the page shipped. That is an
            # operator error, so answer the visitor honestly and log it loudly
            # instead of asking them to reload and try again.
            logger.error(
                "recaptcha.misconfigured: siteverify refused the secret (%s)",
                rejected.reason,
            )
            raise _unavailable("Online booking is temporarily unavailable. Please call us instead.")
        logger.warning("recaptcha.rejected: visitor token refused (%s)", rejected.reason)
        return rejected

    score, action, hostname = _answer(payload)

    if expected_action and action and action != expected_action:
        logger.warning("recaptcha.action_mismatch: expected=%s got=%s", expected_action, action)
        return RecaptchaVerdict(
            verified=False,
            score=score,
            action=action,
            hostname=hostname,
            reason="action-mismatch",
        )

    if score is not None and score < settings.score_min:
        logger.warning("recaptcha.low_score: score=%.2f threshold=%.2f", score, settings.score_min)
        return RecaptchaVerdict(
            verified=False,
            score=score,
            action=action,
            hostname=hostname,
            reason="low-score",
        )

    return RecaptchaVerdict(
        verified=True, score=score, action=action, hostname=hostname, reason="verified"
    )


async def assess(
    token: Optional[str],
    *,
    client_ip: Optional[str] = None,
    allowed_actions: Optional[Any] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> RecaptchaVerdict:
    """Score one token for the lead intake and never raise.

    Difference from ``verify``, and the reason this exists:

    * no secret configured → ``skipped`` (accepted, unscored). A missing server
      secret must not take the enquiry form offline; the honeypot and the fill
      timer still apply, and the row is still stored.
    * verifier unreachable or a body we cannot read → ``unavailable`` (accepted,
      unscored). A visitor must never lose an enquiry because Google was slow.
    * no token → ``missing-token`` with ``unavailable`` set (accepted, unscored).
      Script blockers and offline browsers are visitors too; the client could
      not mint one.
    * Google refused the token, the action is not one of ours, or the score is
      below ``RECAPTCHA_SCORE_MIN`` → unverified, which the service files under
      the spam stage like a filled honeypot.

    ``allowed_actions`` is the set of actions our own forms may declare. The
    site key is shared by the whole site, so a token minted for one form must
    not be replayable on another.
    """
    settings = get_config().recaptcha

    if not settings.is_configured:
        level = logger.warning if get_config().is_development() else logger.error
        level(
            "recaptcha.disabled: no RECAPTCHA_SECRET_KEY, lead intake is stored unscored"
        )
        return RecaptchaVerdict(verified=True, skipped=True, reason="not-configured")

    candidate = (token or "").strip()
    if not candidate:
        # Nothing to grade: a script blocker, an offline browser or a page that
        # never shipped the key. Unscored, not spam.
        return RecaptchaVerdict(verified=False, unavailable=True, reason="missing-token")

    try:
        payload = await _siteverify(
            candidate, client_ip=client_ip, http_client=http_client
        )
    except _VerifierUnreachable:
        return RecaptchaVerdict(verified=False, unavailable=True, reason="verifier-unreachable")

    rejected = _rejected(payload)
    if rejected:
        return rejected

    score, action, hostname = _answer(payload)

    if allowed_actions and (not action or action not in allowed_actions):
        logger.warning("recaptcha.action_mismatch: intake got %s", action or "no action")
        return RecaptchaVerdict(
            verified=False,
            score=score,
            action=action,
            hostname=hostname,
            reason="action-mismatch",
        )

    if score is None:
        # Google answered success without a score: nothing to grade, so the
        # submission is stored unscored rather than assumed to be a bot.
        return RecaptchaVerdict(
            verified=False, unavailable=True, hostname=hostname, reason="missing-score"
        )

    if score < settings.score_min:
        logger.warning(
            "recaptcha.low_score: intake score=%.2f threshold=%.2f", score, settings.score_min
        )
        return RecaptchaVerdict(
            verified=False,
            score=score,
            action=action,
            hostname=hostname,
            reason="low-score",
        )

    return RecaptchaVerdict(
        verified=True, score=score, action=action, hostname=hostname, reason="verified"
    )


__all__ = ["RecaptchaVerdict", "assess", "verify"]

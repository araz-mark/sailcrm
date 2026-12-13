"""Which enquiries are filed under the spam stage, and which are not.

``is_bot_submission`` is the pure policy behind ``SubmissionService``: the
honeypot, the fill timer and the reCAPTCHA verdict in, one boolean out. It is
tested without a database or a network because the shape of the answer is what
decides whether a genuine enquirer ever disappears from the work queue.
"""

from typing import Optional

import pytest

from backend.libs.security.recaptcha import RecaptchaVerdict
from backend.services.forms.src.services.submission_service import (
    is_bot_submission,
    recaptcha_evidence,
    spam_signals,
)


@pytest.mark.parametrize(
    ("honeypot", "submitted_in_ms", "verdict", "expected"),
    [
        # The visitor's own evidence is enough on its own.
        (True, 9000, RecaptchaVerdict(verified=True), True),
        (False, 200, RecaptchaVerdict(verified=True), True),
        # A genuine submission: nothing filled, human pace, good score.
        (False, 9000, RecaptchaVerdict(verified=True), False),
        # A real low score is filed under spam.
        (
            False,
            9000,
            RecaptchaVerdict(verified=False, score=0.1, reason="low-score"),
            True,
        ),
        # Everything Google never answered is stored unscored, not spam: the
        # ``unavailable`` flag is what separates "no verdict" from "bad verdict".
        (
            False,
            9000,
            RecaptchaVerdict(verified=False, unavailable=True, reason="missing-token"),
            False,
        ),
        (False, 9000, RecaptchaVerdict(verified=False, unavailable=True), False),
        (False, 9000, RecaptchaVerdict(verified=True, skipped=True), False),
        # A browser that never reported a fill time is not accused for it.
        (False, None, RecaptchaVerdict(verified=True), False),
    ],
)
def test_spam_needs_evidence_the_verifier_actually_returned(
    honeypot: bool,
    submitted_in_ms: Optional[int],
    verdict: RecaptchaVerdict,
    expected: bool,
) -> None:
    assert (
        is_bot_submission(
            honeypot_filled=honeypot,
            submitted_in_ms=submitted_in_ms,
            verdict=verdict,
        )
        is expected
    )


def test_every_signal_is_named_so_the_drawer_can_explain_it() -> None:
    """The stored slugs are what staff read back, so all three name themselves."""
    assert spam_signals(
        honeypot_filled=True,
        submitted_in_ms=200,
        verdict=RecaptchaVerdict(verified=False, score=0.1, reason="low-score"),
    ) == ["honeypot", "too-fast", "low-score"]


def test_an_unscored_submission_names_no_signal() -> None:
    """No token and no secret are *unscored*; a clean form has nothing to report."""
    assert (
        spam_signals(
            honeypot_filled=False,
            submitted_in_ms=9000,
            verdict=RecaptchaVerdict(verified=False, unavailable=True, reason="missing-token"),
        )
        == []
    )
    assert (
        spam_signals(
            honeypot_filled=False,
            submitted_in_ms=9000,
            verdict=RecaptchaVerdict(verified=True, skipped=True, reason="not-configured"),
        )
        == []
    )


def test_the_stored_verdict_keeps_the_score_and_hides_an_unscored_one() -> None:
    """``verified`` is NULL when Google was never asked; the score rides along."""
    scored = recaptcha_evidence(
        RecaptchaVerdict(
            verified=True,
            score=0.9,
            action="enquiry_card",
            hostname="sial-accountants.co.uk",
            reason="verified",
        )
    )
    assert scored == {
        "score": 0.9,
        "verified": True,
        "reason": "verified",
        "hostname": "sial-accountants.co.uk",
    }

    unscored = recaptcha_evidence(
        RecaptchaVerdict(verified=False, unavailable=True, reason="missing-token")
    )
    assert unscored["verified"] is None
    assert unscored["score"] is None
    # The reason survives: "missing-token" explains the blank score.
    assert unscored["reason"] == "missing-token"

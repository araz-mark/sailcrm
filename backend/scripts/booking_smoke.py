"""Book one call end to end, then prove the second attempt books nothing.

BookCallStrategy.md §12 makes this script the acceptance gate for P1: a scripted
``drafts → availability → confirm`` round trip must create one booking, one lead,
one submission (only when the lead is new) and N answer rows — and a second
confirm of the same draft must answer a replay and write nothing.

It drives the services, not the HTTP layer, so what is exercised is the same code
the routers call; only the gateway envelope is skipped.

Usage (from the repo root):

    python backend/scripts/booking_smoke.py
    python backend/scripts/booking_smoke.py --confirm --email you@example.com --skip-recaptcha
    python backend/scripts/booking_smoke.py --confirm --email you@example.com --recaptcha-token <v3 token>

Without ``--confirm`` it reads the diary and writes exactly one ``booking_drafts``
row: nothing is booked and nobody is emailed. With ``--confirm`` it books a real
invitee in Calendly, which is why ``--email`` is then required — the appointment
is cancelled afterwards from the printed ``cancel_url`` if it was not wanted.

``--skip-recaptcha`` (development only) injects an already-verified verdict,
because a v3 token can only be minted by a browser. It proves our flow; it does
not prove Google's verdict, which the browser test in P2 covers.

Exit codes: 0 every check passed, 1 a check failed or configuration is missing,
2 Calendly or the database could not be reached.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

# Repo root (parent of backend/) so ``backend.*`` imports resolve when this file
# is executed directly.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# The columns a replay must leave untouched. Anything else in the snapshot is
# informational.
_PROOF_FIELDS = ("bookings", "leads", "submissions", "answers", "booking_ref", "booking_status")


def _load_env_file() -> Optional[Path]:
    """Load the environment file before importing the app config.

    ``libs/common/config.py`` looks for ``.env.<APP_ENVIRONMENT>`` at the repo
    root, while this workspace keeps the file at ``backend/env.development``.
    Trying both here is what makes the script runnable without a wrapper.
    """
    from dotenv import load_dotenv

    environment = os.environ.get("APP_ENVIRONMENT", "development").strip() or "development"
    candidates = (
        _PROJECT_ROOT / f".env.{environment}",
        _PROJECT_ROOT / "backend" / f"env.{environment}",
        _PROJECT_ROOT / "backend" / f".env.{environment}",
        _PROJECT_ROOT / ".env.local",
    )
    for candidate in candidates:
        if candidate.is_file():
            load_dotenv(candidate, override=True)
            return candidate
    return None


def _mask(value: Optional[str]) -> str:
    """Report that a secret exists, never any of it."""
    text = (value or "").strip()
    if not text:
        return "<empty>"
    return f"{'*' * 8} (len={len(text)})"


def _error_code(exc: BaseException) -> str:
    code = getattr(exc, "error_code", None)
    return str(getattr(code, "value", code) or exc.__class__.__name__)


def _smoke_answers(profession_id: str) -> Dict[str, Any]:
    """One valid answer per visible option question.

    The point is rows, not realism: every question that can be answered from a
    list gets its first still-offered option, so confirm has N answers to store
    and the qualification rules have something to read.
    """
    from backend.services.booking.src.domain import questionnaire

    answers: Dict[str, Any] = {}
    for question in questionnaire.questions_for(profession_id):
        if question.type not in questionnaire.OPTION_TYPES:
            continue
        # A follow-up question is only asked once the answer that reveals it is
        # in, so visibility is evaluated against the answers gathered so far.
        if not questionnaire.is_visible(question, answers):
            continue
        choice = next(
            (
                option.value
                for option in question.options
                if not option.other and questionnaire.option_visible(option, answers)
            ),
            None,
        )
        if choice is None:
            continue
        answers[question.id] = [choice]
    # Lenient is what the draft does on save; strict is what confirm does.
    return questionnaire.normalise(profession_id, answers, strict=False)


async def _snapshot(token: str) -> Dict[str, Any]:
    """This draft's rows plus the table totals a replay must not move."""
    from backend.libs.db.connection import get_db_connection
    from backend.services.booking.src.services.draft_service import hash_token

    state: Dict[str, Any] = {"found": False, "booking_id": None, "lead_id": None, "answers": 0}
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT d.status AS draft_status,
                       b.id AS booking_id, b.status AS booking_status, b.booking_ref,
                       b.lead_id, b.start_utc, b.end_utc, b.join_url, b.cancel_url
                FROM booking_drafts d
                LEFT JOIN bookings b ON b.draft_id = d.id
                WHERE d.token_hash = %s
                """,
                (hash_token(token),),
            )
            row = await cur.fetchone()
            if row is None:
                return state
            state.update(dict(row))
            state["found"] = True

            if row["booking_id"] is not None:
                await cur.execute(
                    "SELECT count(*) AS n FROM booking_question_answers WHERE booking_id = %s",
                    (row["booking_id"],),
                )
                state["answers"] = (await cur.fetchone())["n"]

            await cur.execute(
                """
                SELECT (SELECT count(*) FROM bookings) AS bookings,
                       (SELECT count(*) FROM leads) AS leads,
                       (SELECT count(*) FROM form_submissions) AS submissions
                """
            )
            state.update(dict(await cur.fetchone()))
    return state


def _proof(state: Dict[str, Any]) -> Dict[str, Any]:
    return {field: state.get(field) for field in _PROOF_FIELDS}


def _check(problems: List[str], condition: bool, message: str) -> None:
    if not condition:
        problems.append(message)


async def _smoke(args: argparse.Namespace) -> int:
    from backend.libs.common.config import get_config
    from backend.libs.common.exceptions import BusinessLogicException, ValidationException
    from backend.libs.integrations.calendly import CalendlyError
    from backend.libs.security.recaptcha import RecaptchaVerdict
    from backend.services.booking.src.domain import questionnaire
    from backend.services.booking.src.domain.schemas import (
        ConfirmRequest,
        ContactPayload,
        DraftSaveRequest,
    )
    from backend.services.booking.src.services.availability_service import (
        get_availability_service,
        to_iso_z,
    )
    from backend.services.booking.src.services.booking_service import BookingService
    from backend.services.booking.src.services.draft_service import get_draft_service

    problems: List[str] = []
    settings = get_config()

    # ------------------------------------------------------- 1. availability --
    print("== Availability ==")
    payload = await get_availability_service().availability(None, args.days)
    slots: List[str] = payload["slots"]
    print(f"  event_type: {payload['event_type']}")
    print(f"  timezone:   {payload['timezone']} ({payload['duration_minutes']} min)")
    print(f"  slots:      {len(slots)} over the next {args.days} day(s)")
    if not slots:
        print("\nFAIL: the diary is empty - check working hours, buffers and the minimum")
        print("      scheduling notice in Calendly, then run calendly_probe.py.")
        return 1
    print(f"  first:      {slots[0]}")
    print(f"  last:       {slots[-1]}")

    if args.slot:
        try:
            chosen = to_iso_z(datetime.fromisoformat(args.slot.replace("Z", "+00:00")))
        except ValueError:
            print(f"\nFAIL: --slot {args.slot!r} is not an ISO instant")
            return 1
        if chosen not in slots:
            print(f"\nFAIL: {chosen} is not in the diary - omit --slot to take the first slot")
            return 1
    else:
        chosen = slots[0]

    # ------------------------------------------------------------- 2. draft --
    print("\n== Draft ==")
    answers = _smoke_answers(args.profession)
    saved = await get_draft_service().save(
        DraftSaveRequest(
            profession=args.profession,
            method=args.method,
            slot_start=chosen,
            contact=ContactPayload(
                first_name=args.first_name,
                last_name=args.last_name,
                email=args.email,
                telephone=args.telephone,
            ),
            answers=answers,
            source_page=args.source_page,
        )
    )
    token = saved["token"]
    print(f"  token:      {_mask(token)} (shown once; only its digest is stored)")
    print(f"  status:     {saved['status']}  expires {saved['expires_at']}")
    print(f"  slot:       {chosen} ({args.method}, {args.profession})")

    # Reading it back is the resume path the wizard depends on.
    resumed = await get_draft_service().get(token)
    print(f"  resumed:    {resumed['status']} with {len(resumed['answers'])} answer(s)")
    _check(problems, resumed["answers"] == answers, "the draft did not read back the answers it was saved with")
    _check(problems, resumed["slot_start"] is not None, "the draft lost its slot on save")

    expected_rows = questionnaire.answer_rows(args.profession, resumed["answers"])
    print(f"  answers:    {len(resumed['answers'])} question(s), {len(expected_rows)} row(s) at confirm")
    for row in expected_rows:
        shown = ", ".join(row["answer_values"]) or row["answer_text"] or "-"
        print(f"    - {row['question_id']}: {shown}")

    before = await _snapshot(token)
    _check(problems, before["found"], "the draft row was not found in the database")
    _check(problems, before["booking_id"] is None, "a booking already exists for a brand new draft")
    print(f"  totals now: {before['bookings']} booking(s), {before['leads']} lead(s), "
          f"{before['submissions']} submission(s)")

    if not args.confirm:
        print("\n== Confirm (skipped) ==")
        print("  Nothing was booked and nobody was emailed; the draft above is the only row")
        print("  and it expires on its own (14 days). Re-run with")
        print("  --confirm --email <address> (and --skip-recaptcha in development) to book it.")
        return 0

    # --------------------------------------------------- 3. reCAPTCHA choice --
    verifier = None
    if args.skip_recaptcha:
        if not settings.is_development():
            print("\nFAIL: --skip-recaptcha is only allowed in development")
            return 1
        print("\n  reCAPTCHA: bypassed (--skip-recaptcha); the browser verdict is still unproven")

        async def _verified(token, *, client_ip=None):  # noqa: ANN001 - matches verify()
            return RecaptchaVerdict(verified=True, skipped=True, reason="smoke-script")

        verifier = _verified
    elif settings.recaptcha.is_configured and not args.recaptcha_token:
        print("\nFAIL: RECAPTCHA_SECRET_KEY is set, so a real v3 token is required.")
        print("      Pass --recaptcha-token <token from the browser>, or use")
        print("      --skip-recaptcha in development to prove the booking flow alone.")
        return 1

    # ----------------------------------------------------------- 4. confirm --
    print("\n== Confirm ==")
    service = BookingService(verify_recaptcha=verifier)
    booking = await service.confirm(
        ConfirmRequest(consent=True, recaptcha_token=args.recaptcha_token),
        token=token,
        user_agent="booking-smoke",
    )
    print(f"  reference:  {booking.get('booking_ref')} ({booking.get('status')})")
    print(f"  when:       {booking.get('start_utc')} for {booking.get('duration_minutes')} min")
    print(f"  lead:       {booking.get('lead_id')}")
    print(f"  replay:     {booking.get('replay')}")
    if booking.get("join_url"):
        print(f"  join:       {booking['join_url']}")

    after = await _snapshot(token)
    print(f"  totals now: {after['bookings']} booking(s), {after['leads']} lead(s), "
          f"{after['submissions']} submission(s)")
    print(f"  this call:  {after['answers']} answer row(s), draft {after.get('draft_status')}")

    deltas = {field: (after.get(field) or 0) - (before.get(field) or 0) for field in ("bookings", "leads", "submissions")}
    print(f"  created:    {deltas['bookings']} booking, {deltas['leads']} lead, "
          f"{deltas['submissions']} submission (only when the lead is new)")

    _check(problems, deltas["bookings"] == 1, "confirm did not create exactly one booking")
    _check(problems, 0 <= deltas["leads"] <= 1, "confirm created more than one lead")
    _check(problems, 0 <= deltas["submissions"] <= 1, "confirm created more than one submission")
    _check(
        problems,
        deltas["submissions"] == 0 or deltas["leads"] == 1,
        "a submission was created without a lead",
    )
    _check(problems, after.get("booking_status") == "booked", "the booking row is not 'booked'")
    _check(problems, after.get("draft_status") == "booked", "the draft did not become 'booked'")
    _check(problems, bool(after.get("lead_id")), "the booking was not attached to a lead")
    _check(
        problems,
        after["answers"] == len(expected_rows),
        f"expected {len(expected_rows)} answer row(s), found {after['answers']}",
    )

    # ------------------------------------------------------------ 5. replay --
    print("\n== Second confirm (same draft) ==")
    again = await service.confirm(
        ConfirmRequest(consent=True, recaptcha_token=args.recaptcha_token),
        token=token,
        user_agent="booking-smoke",
    )
    replayed = await _snapshot(token)
    unchanged = _proof(replayed) == _proof(after)
    print(f"  reference:  {again.get('booking_ref')}")
    print(f"  replay:     {again.get('replay')}")
    print(f"  created:    {'nothing' if unchanged else 'something - see the failures'}")

    _check(problems, again.get("replay") is True, "the second confirm booked again instead of replaying")
    _check(problems, again.get("booking_ref") == booking.get("booking_ref"), "the replay named a different booking")
    _check(problems, unchanged, "the second confirm changed the database")

    if after.get("cancel_url"):
        print(f"  cancel:     {after['cancel_url']}")
        print("  The appointment is real: cancel it there if this was only a smoke test.")

    if problems:
        print("\n== Failures ==")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print(
        "\nPASS: drafts → availability → confirm booked once, and the repeat "
        "answered a replay without writing."
    )
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Book one call through the booking services, then prove the replay.",
        epilog=(
            "Without --confirm this script only reads the diary and writes one draft. "
            "With --confirm it books a real Calendly invitee."
        ),
    )
    parser.add_argument("--confirm", action="store_true", help="Book the chosen slot (writes a real invitee)")
    parser.add_argument("--days", type=int, default=14, help="Availability window to read (1-31, default 14)")
    parser.add_argument("--slot", help="ISO instant to book; defaults to the first available slot")
    parser.add_argument("--profession", default="salaried-gp", help="Profession slug (default salaried-gp)")
    parser.add_argument("--method", default="zoom", choices=("zoom", "teams", "phone"), help="Meeting method")
    parser.add_argument("--email", help="Invitee address; required with --confirm")
    parser.add_argument("--first-name", default="Booking", help="Invitee first name")
    parser.add_argument("--last-name", default="Smoke Test", help="Invitee last name")
    parser.add_argument("--telephone", default="07700 900123", help="Dialable number (phone method needs it)")
    parser.add_argument("--source-page", default="/book-a-call/", help="Page the visitor booked from")
    parser.add_argument(
        "--skip-recaptcha",
        action="store_true",
        help="Inject a verified verdict (development only; proves our flow, not Google's)",
    )
    parser.add_argument("--recaptcha-token", help="A real v3 token, when RECAPTCHA_SECRET_KEY is set")
    args = parser.parse_args(argv)

    if not 1 <= args.days <= 31:
        parser.error("--days must be between 1 and 31")
    if args.confirm and not (args.email or "").strip():
        parser.error("--confirm needs --email: it books a real invitee and Calendly emails them")

    env_file = _load_env_file()
    print(f"env file: {env_file if env_file else '<none found - using process environment>'}\n")

    # Psycopg's async mode cannot use Windows' default ProactorEventLoop, and the
    # policy has to be replaced before ``asyncio.run`` creates the loop
    # (``libs/db/connection.py`` also sets it, but only once it is imported —
    # which happens inside the loop this script is about to start).
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    # Imported after the env file is loaded: ``config`` reads it at import time.
    from backend.libs.common.exceptions import BusinessLogicException, ValidationException
    from backend.libs.integrations.calendly import CalendlyError

    try:
        return asyncio.run(_smoke(args))
    except (ValidationException, BusinessLogicException) as exc:
        field = getattr(exc, "field", None)
        status = getattr(exc, "http_status", None)
        print(f"\nFAIL: {_error_code(exc)}: {exc.message}")
        print(f"      field={field or '<none>'} status={status or '<none>'}")
        return 1
    except CalendlyError as exc:
        print(f"\nFAIL: Calendly - {exc.error_code}: {exc.message} (status={exc.status_code})")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

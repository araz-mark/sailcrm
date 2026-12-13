#!/usr/bin/env python3
"""Verify the Calendly account is configured the way the booking flow assumes.

BookCallStrategy.md §7.2 makes this script the authoritative answer to two
questions that cannot be answered from our own code:

1. Does ``CALENDLY_EVENT_TYPE_URI`` resolve, and is it the 30-minute discovery
   call the wizard renders?
2. Which location kinds does that event type actually offer? The wizard lets the
   visitor choose Phone / Microsoft Teams / Zoom, but Calendly answers ``400``
   for a kind the event type does not have — so a phone option that is not
   configured must be known *before* the first real booking, not discovered by a
   visitor. If it is missing, either add it in the Calendly UI (two minutes) or
   leave ``CALENDLY_LOCATION_PHONE`` blank and accept the documented fallback
   plus ``location_fallback = true`` on the booking row.

Usage (from the repo root):

    python backend/scripts/calendly_probe.py
    python backend/scripts/calendly_probe.py --availability-days 14

It only reads: no invitee is created, no event is booked.

Exit codes: 0 everything checks out, 1 misconfiguration, 2 auth/network failure.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

# Repo root (parent of backend/) so ``backend.*`` imports resolve when this file
# is executed directly.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# Candidate shapes Calendly has used for "the location options on this event
# type". The probe reports whichever one is present instead of assuming a shape
# that may have moved.
_LOCATION_KEYS = ("locations", "location_configurations", "location")
_QUESTION_KEYS = ("booking_questions", "questions", "custom_questions")


def _load_env_file() -> Optional[Path]:
    """Load the environment file before importing the app config.

    ``libs/common/config.py`` looks for ``.env.<APP_ENVIRONMENT>`` at the repo
    root, while this workspace keeps the file at ``backend/env.development``.
    Trying both here is what makes the probe runnable without a wrapper script.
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
    text = (value or "").strip()
    if not text:
        return "<empty>"
    return f"{'*' * 8} (len={len(text)})"


def _location_kinds(resource: Mapping[str, Any]) -> List[str]:
    """Every configured location kind on an event type, whatever key holds it."""
    kinds: List[str] = []
    for key in _LOCATION_KEYS:
        value = resource.get(key)
        if not value:
            continue
        items: Iterable[Any] = value if isinstance(value, (list, tuple)) else [value]
        for item in items:
            if isinstance(item, Mapping):
                kind = item.get("kind") or item.get("type") or item.get("location_kind")
                if kind:
                    kinds.append(str(kind))
            elif isinstance(item, str) and item.strip():
                kinds.append(item.strip())
    return sorted(set(kinds))


def _questions(resource: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    for key in _QUESTION_KEYS:
        value = resource.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, Mapping)]
    return []


def _print_event_type(resource: Mapping[str, Any], kinds: List[str], questions: Sequence[Mapping[str, Any]]) -> None:
    print(f"  name:      {resource.get('name') or '<unnamed>'}")
    print(f"  uri:       {resource.get('uri') or '<missing>'}")
    print(f"  duration:  {resource.get('duration')} min ({resource.get('duration_type') or 'fixed'})")
    print(f"  active:    {resource.get('active')}")
    print(f"  booking:   {resource.get('scheduling_url') or '<none>'}")
    print(f"  locations: {', '.join(kinds) if kinds else '<not exposed by the API>'}")
    if questions:
        for question in questions:
            required = "required" if question.get("required") else "optional"
            print(f"    - [{required}] {question.get('name') or question.get('question')}")
    else:
        print("  questions: <none exposed>")


async def _probe(availability_days: int) -> int:
    from backend.libs.common.config import get_config
    from backend.libs.integrations.calendly import (
        CalendlyAuthError,
        CalendlyClient,
        CalendlyError,
        CalendlyUnavailableError,
    )

    cfg = get_config().calendly
    failures: List[str] = []
    warnings: List[str] = []

    print("== Calendly configuration ==")
    print(f"  enabled:        {cfg.enabled}")
    print(f"  api_token:      {_mask(cfg.api_token)}")
    print(f"  event_type_uri: {cfg.event_type_uri or '<empty>'}")
    print(f"  organization:   {cfg.organization_uri or '<empty>'}")
    print(f"  location_zoom:  {cfg.location_zoom or '<empty>'}")
    print(f"  location_teams: {cfg.location_teams or '<empty>'}")
    print(f"  location_phone: {cfg.location_phone or '<empty>'}")

    if not cfg.enabled:
        print("\nFAIL: CALENDLY_ENABLED is false - the wizard would fall back to the public link.")
        return 1
    if not (cfg.api_token or "").strip():
        print("\nFAIL: CALENDLY_API_TOKEN is empty.")
        return 1
    if not (cfg.event_type_uri or "").strip():
        print("\nFAIL: CALENDLY_EVENT_TYPE_URI is empty.")
        return 1

    try:
        async with CalendlyClient(cfg) as client:
            print("\n== Authenticated user ==")
            user = await client.get_current_user()
            user_uri = str(user.get("uri") or "")
            print(f"  uri:      {user_uri or '<missing>'}")
            print(f"  name:     {user.get('name') or '<unnamed>'}")
            print(f"  email:    {user.get('email') or '<none>'}")
            print(f"  timezone: {user.get('timezone') or '<none>'}")
            if not user_uri:
                failures.append("GET /users/me returned no user uri - the token may lack users:read")

            print("\n== Event types ==")
            try:
                event_types = await client.list_event_types(
                    organization_uri=cfg.organization_uri, user_uri=user_uri or None
                )
            except CalendlyError as exc:
                event_types = []
                warnings.append(f"could not list event types: {exc.error_code} ({exc.message})")

            target = (cfg.event_type_uri or "").strip()
            seen_target = False
            for item in event_types:
                kinds = _location_kinds(item)
                marker = "->" if str(item.get("uri") or "").strip() == target else "  "
                print(f" {marker} {item.get('name') or '<unnamed>'} | {item.get('duration')} min | {item.get('uri')}")
                if marker == "->":
                    seen_target = True
                    print(f"      locations: {', '.join(kinds) if kinds else '<not exposed>'}")
            if event_types and not seen_target:
                failures.append(
                    "CALENDLY_EVENT_TYPE_URI is not in the organisation's event type list "
                    "(check the URI, or the organisation URI)"
                )

            print("\n== Target event type ==")
            resource = await client.get_event_type(target)
            kinds = _location_kinds(resource)
            questions = _questions(resource)
            _print_event_type(resource, kinds, questions)
            print(f"  fields:   {', '.join(sorted(resource.keys()))}")

            if str(resource.get("uri") or "").strip() != target:
                failures.append("GET on CALENDLY_EVENT_TYPE_URI returned a different resource")
            duration = resource.get("duration")
            if isinstance(duration, int) and duration != cfg.duration_minutes:
                warnings.append(
                    f"event type is {duration} minutes but CALENDLY_DURATION_MINUTES is "
                    f"{cfg.duration_minutes}; the event type wins"
                )
            if any(question.get("required") for question in questions):
                failures.append(
                    "the event type has required booking-page questions; POST /invitees cannot "
                    "answer them, so they must be removed in Calendly"
                )

            if kinds:
                for label, value in (
                    ("CALENDLY_LOCATION_ZOOM", cfg.location_zoom),
                    ("CALENDLY_LOCATION_TEAMS", cfg.location_teams),
                    ("CALENDLY_LOCATION_PHONE", cfg.location_phone),
                ):
                    requested = (value or "").strip()
                    if requested and requested not in kinds:
                        failures.append(
                            f"{label}={requested} is not configured on this event type "
                            f"(available: {', '.join(kinds)})"
                        )
                phone_kinds = [kind for kind in kinds if "call" in kind or kind == "custom"]
                if phone_kinds:
                    usable = [kind for kind in phone_kinds if kind != "outbound_call"]
                    print(f"\n  phone: event type offers {', '.join(phone_kinds)}")
                    if usable:
                        print(f"         set CALENDLY_LOCATION_PHONE={usable[0]}")
                    else:
                        print(
                            "         outbound_call is unusable via POST /invitees: Calendly dials the"
                        )
                        print(
                            "         invitee's number, which only the booking page can collect."
                        )
                        print(
                            "         Leave CALENDLY_LOCATION_PHONE blank (phone bookings get"
                        )
                        print(
                            "         location_fallback=true) or add an inbound_call/custom kind in Calendly."
                        )
                else:
                    warnings.append(
                        "no phone location kind on the event type: leave CALENDLY_LOCATION_PHONE "
                        "blank and accept location_fallback=true, or add the Phone option in Calendly"
                    )
            else:
                warnings.append(
                    "the API did not expose location options for the event type; the first real "
                    "booking is the proof (see §7.3)"
                )

            print(f"\n== Availability (next {availability_days} days) ==")
            start = datetime.now(timezone.utc)
            slots = await client.get_available_times(start, start + timedelta(days=availability_days))
            print(f"  slots: {len(slots)}")
            if slots:
                print(f"  first: {slots[0]}")
                print(f"  last:  {slots[-1]}")
            else:
                warnings.append(
                    "no availability in the window - check working hours, buffers and the "
                    "minimum scheduling notice in Calendly"
                )

    except CalendlyAuthError as exc:
        print(f"\nFAIL: authentication rejected - {exc.error_code}: {exc.message}")
        print("      The PAT is invalid, expired or missing a required scope.")
        return 2
    except CalendlyUnavailableError as exc:
        print(f"\nFAIL: Calendly unreachable - {exc.error_code}: {exc.message}")
        return 2
    except CalendlyError as exc:
        print(f"\nFAIL: {exc.error_code}: {exc.message} (status={exc.status_code})")
        return 2

    if warnings:
        print("\n== Warnings ==")
        for warning in warnings:
            print(f"  - {warning}")

    if failures:
        print("\n== Failures ==")
        for failure in failures:
            print(f"  - {failure}")
        return 1

    print("\nPASS: the event type resolves and every configured location kind is available.")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the Calendly account for the booking wizard.")
    parser.add_argument(
        "--availability-days",
        type=int,
        default=7,
        help="Window to read availability for (1-31, default 7)",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.availability_days <= 31:
        parser.error("--availability-days must be between 1 and 31")

    env_file = _load_env_file()
    print(f"env file: {env_file if env_file else '<none found - using process environment>'}\n")
    return asyncio.run(_probe(args.availability_days))


if __name__ == "__main__":
    raise SystemExit(main())

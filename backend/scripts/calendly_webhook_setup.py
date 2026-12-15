#!/usr/bin/env python3
"""Inspect or register the Calendly webhook subscription for the diary.

Calendly pushes ``invitee.created`` / ``invitee.canceled`` to
``/api/v1/webhooks/calendly``; everything else (importing meetings booked
directly in Calendly, catching up after downtime) is handled by the periodic
reconciliation sweep and ``POST /api/v1/bookings/sync``.

Calendly is write-only about the signing key: it never returns the secret, so
the value registered here must already be the one stored in
``CALENDLY_WEBHOOK_SIGNING_KEY`` for the running API. Generate one first::

    python backend/scripts/calendly_webhook_setup.py --generate-key

Then set ``CALENDLY_WEBHOOK_URL`` (the public HTTPS callback URL ending in
``/api/v1/webhooks/calendly``) and ``CALENDLY_WEBHOOK_SIGNING_KEY`` in the
backend environment, and register:

    python backend/scripts/calendly_webhook_setup.py                  # list
    python backend/scripts/calendly_webhook_setup.py --register       # create once
    python backend/scripts/calendly_webhook_setup.py --register --replace
    python backend/scripts/calendly_webhook_setup.py --delete <uri>

``--register`` treats Calendly's ``409`` ("already registered") as success. A
Personal Access Token owned by a Calendly organization admin/owner is required
to create organization-scoped subscriptions.

Exit codes: 0 success, 1 misconfiguration, 2 auth/network failure.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import sys
from pathlib import Path
from typing import Any, List, Mapping, Optional, Sequence
from urllib.parse import urlparse

# Repo root (parent of backend/) so ``backend.*`` imports resolve when this file
# is executed directly.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

_WEBHOOK_PATH = "/api/v1/webhooks/calendly"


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


def _subscription_url(item: Mapping[str, Any]) -> str:
    return str(item.get("callback_url") or item.get("url") or "").strip()


def _print_subscription(item: Mapping[str, Any], target_url: str) -> None:
    url = _subscription_url(item)
    marker = "->" if target_url and url == target_url else "  "
    events = item.get("events") or []
    print(f" {marker} {item.get('uri') or '<no uri>'}")
    print(f"      url:    {url or '<none>'}")
    print(f"      events: {', '.join(str(event) for event in events) or '<none>'}")
    print(f"      scope:  {item.get('scope') or '<unknown>'}  state: {item.get('state') or '<unknown>'}")


def _validate_url(url: str) -> List[str]:
    """Return the reasons ``url`` cannot be registered with Calendly."""
    problems: List[str] = []
    parsed = urlparse(url)
    if parsed.scheme != "https":
        problems.append("CALENDLY_WEBHOOK_URL must be https:// (Calendly refuses plain http)")
    if not parsed.netloc:
        problems.append("CALENDLY_WEBHOOK_URL has no host")
    if parsed.path.rstrip("/") != _WEBHOOK_PATH:
        problems.append(
            f"CALENDLY_WEBHOOK_URL should end with {_WEBHOOK_PATH} (got {parsed.path or '/'})"
        )
    return problems


async def _run(args: argparse.Namespace) -> int:
    from backend.libs.common.config import get_config
    from backend.libs.integrations.calendly import (
        CalendlyAuthError,
        CalendlyClient,
        CalendlyConflictError,
        CalendlyError,
        CalendlyUnavailableError,
    )
    from backend.services.booking.src.services.calendly_sync_service import (
        WEBHOOK_EVENTS,
    )

    cfg = get_config().calendly
    target_url = (args.url or cfg.webhook_url or "").strip()
    signing_key = (args.signing_key or cfg.webhook_signing_key or "").strip()

    print("== Calendly webhook configuration ==")
    print(f"  enabled:        {cfg.enabled}")
    print(f"  api_token:      {_mask(cfg.api_token)}")
    print(f"  organization:   {cfg.organization_uri or '<empty>'}")
    print(f"  webhook_url:    {target_url or '<empty>'}")
    print(f"  signing_key:    {_mask(signing_key)}")
    print(f"  sync_enabled:   {cfg.sync_enabled} (every {cfg.sync_interval_seconds}s, -{cfg.sync_past_days}d/+{cfg.sync_future_days}d)")

    failures: List[str] = []
    if not cfg.enabled:
        failures.append("CALENDLY_ENABLED is false")
    if not (cfg.api_token or "").strip():
        failures.append("CALENDLY_API_TOKEN is empty")

    deleting = bool(args.delete)
    if deleting:
        pass
    else:
        if not (cfg.organization_uri or "").strip():
            failures.append("CALENDLY_ORGANIZATION_URI is empty")
        if args.register:
            if not target_url:
                failures.append("CALENDLY_WEBHOOK_URL is empty (or pass --url)")
            else:
                failures.extend(_validate_url(target_url))
            if not signing_key:
                failures.append(
                    "CALENDLY_WEBHOOK_SIGNING_KEY is empty (run --generate-key, then set it)"
                )
            elif len(signing_key) < 16:
                failures.append("CALENDLY_WEBHOOK_SIGNING_KEY is too short (use --generate-key)")

    if failures:
        print("\n== Configuration problems ==")
        for problem in failures:
            print(f"  - {problem}")
        return 1

    try:
        async with CalendlyClient(cfg) as client:
            if deleting:
                await client.delete_webhook_subscription(args.delete)
                print(f"\nDeleted webhook subscription: {args.delete}")
                return 0

            existing = await client.list_webhook_subscriptions(cfg.organization_uri)
            print(f"\n== Existing subscriptions ({len(existing)}) ==")
            for item in existing:
                _print_subscription(item, target_url)
            if not existing:
                print("  <none>")

            matching = [item for item in existing if _subscription_url(item) == target_url]

            if args.register:
                if args.replace:
                    for item in matching:
                        uri = str(item.get("uri") or "").strip()
                        if uri:
                            await client.delete_webhook_subscription(uri)
                            print(f"\nDeleted existing subscription on this URL: {uri}")
                    matching = []

                try:
                    created = await client.create_webhook_subscription(
                        url=target_url,
                        events=list(WEBHOOK_EVENTS),
                        organization_uri=cfg.organization_uri,
                        signing_key=signing_key,
                    )
                except CalendlyConflictError as exc:
                    print(
                        f"\nCalendly answered 409 ({exc.message}): a subscription for this URL"
                        " is already registered."
                    )
                    for item in matching:
                        _print_subscription(item, target_url)
                    print(
                        "  Use --register --replace to rotate it (delete and recreate with"
                        " the current signing key)."
                    )
                    return 0

                print("\nRegistered webhook subscription:")
                _print_subscription(created, target_url)
                print(
                    "\nNext: deploy the API with the same CALENDLY_WEBHOOK_URL signing key in"
                    " CALENDLY_WEBHOOK_SIGNING_KEY, then POST /api/v1/bookings/sync once to"
                    " backfill existing meetings."
                )
                return 0

            if target_url and not matching:
                print(
                    "\nNo subscription matches CALENDLY_WEBHOOK_URL yet; run with --register to"
                    " create it."
                )

    except CalendlyAuthError as exc:
        print(f"\nFAIL: authentication rejected - {exc.error_code}: {exc.message}")
        print(
            "      The PAT is invalid, expired, lacks webhooks scope, or its owner is not a"
            " Calendly organization admin/owner."
        )
        return 2
    except CalendlyUnavailableError as exc:
        print(f"\nFAIL: Calendly unreachable - {exc.error_code}: {exc.message}")
        return 2
    except CalendlyError as exc:
        print(f"\nFAIL: {exc.error_code}: {exc.message} (status={exc.status_code})")
        return 2

    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect or register the Calendly webhook subscription."
    )
    parser.add_argument(
        "--register",
        action="store_true",
        help="Create the subscription for CALENDLY_WEBHOOK_URL",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="With --register: delete an existing subscription on the same URL first",
    )
    parser.add_argument(
        "--url",
        default=None,
        help="Override CALENDLY_WEBHOOK_URL for this run",
    )
    parser.add_argument(
        "--signing-key",
        default=None,
        help="Override CALENDLY_WEBHOOK_SIGNING_KEY for this run (prefer the env var)",
    )
    parser.add_argument(
        "--delete",
        metavar="SUBSCRIPTION_URI",
        default=None,
        help="Delete one subscription by its Calendly URI",
    )
    parser.add_argument(
        "--generate-key",
        action="store_true",
        help="Print a fresh signing key and exit",
    )
    args = parser.parse_args(argv)

    if args.generate_key:
        print(secrets.token_urlsafe(32))
        print("\nStore this as CALENDLY_WEBHOOK_SIGNING_KEY before running --register.")
        return 0

    if args.replace and not args.register:
        parser.error("--replace requires --register")

    env_file = _load_env_file()
    print(f"env file: {env_file if env_file else '<none found - using process environment>'}\n")
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())

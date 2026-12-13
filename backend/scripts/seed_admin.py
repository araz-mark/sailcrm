#!/usr/bin/env python3
"""Create — or reset — the first back-office administrator.

There is no public signup and no email delivery, so the very first ADMIN comes
from this script; every other account is created from the admin panel.

Usage (from the repo root):

    python backend/scripts/seed_admin.py --email admin@sialaccountants.com
    python backend/scripts/seed_admin.py --email admin@... --password '...' --name 'Ops Lead'

The password comes from ``--password``, ``ADMIN_PASSWORD`` or an interactive
prompt (in that order) and is never printed or logged. Re-running with an email
that already exists resets that account's password, role and status, which is
also the recovery path when the only administrator is locked out.

Exit codes: 0 success, 2 bad arguments, 1 validation or database failure.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import psycopg
from psycopg.rows import dict_row

# Repo root (parent of backend/) so ``backend.*`` imports resolve when this file
# is executed directly.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

if TYPE_CHECKING:  # imports below are deferred so --help needs no database env
    from backend.libs.contracts.models.user import UserRole, UserStatus

_UPSERT_ADMIN = """
INSERT INTO users (email, password_hash, name, role, status)
VALUES (%s, %s, %s, %s, %s)
ON CONFLICT (email) DO UPDATE
    SET password_hash = EXCLUDED.password_hash,
        name = COALESCE(EXCLUDED.name, users.name),
        role = EXCLUDED.role,
        status = EXCLUDED.status
RETURNING id, email, role, status, (xmax = 0) AS inserted
"""


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed or reset a SIAL Accountants administrator account.",
    )
    parser.add_argument(
        "--email",
        default=os.getenv("ADMIN_EMAIL"),
        help="Administrator email (default: ADMIN_EMAIL)",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("ADMIN_PASSWORD"),
        help="Password, at least as strong as the auth policy (default: ADMIN_PASSWORD, else prompt)",
    )
    parser.add_argument(
        "--name",
        default=os.getenv("ADMIN_NAME"),
        help="Display name (optional, default: ADMIN_NAME)",
    )
    return parser.parse_args(argv)


def _validated_email(raw: Optional[str]) -> str:
    from backend.libs.common.utils import DataValidator

    if not raw:
        raise SystemExit("An email is required: pass --email or set ADMIN_EMAIL.")
    result = DataValidator.validate_email_address(raw)
    if not result.is_valid:
        raise SystemExit(f"Invalid email: {', '.join(result.errors)}")
    return raw.strip().lower()


def _validated_password(raw: Optional[str]) -> str:
    from backend.libs.common.utils import DataValidator

    password = raw if raw else getpass.getpass("Password for the administrator account: ")
    if not password:
        raise SystemExit("A password is required (--password, ADMIN_PASSWORD or the prompt).")
    strength = DataValidator.validate_password_strength(password)
    if not strength.is_valid:
        raise SystemExit(f"Weak password: {', '.join(strength.errors)}")
    return password


async def _upsert_admin(email: str, name: Optional[str], password: str) -> tuple[str, str, str]:
    """Write the account; return ``(id, action, role)``."""
    from backend.libs.common.config import get_config
    from backend.libs.common.utils import SecurityUtils
    from backend.libs.contracts.models.user import UserRole, UserStatus

    url = get_config().database.get_connection_url()
    async with await psycopg.AsyncConnection.connect(url, row_factory=dict_row) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                _UPSERT_ADMIN,
                (
                    email,
                    SecurityUtils.hash_password(password),
                    name.strip() if name else None,
                    UserRole.ADMIN.value,
                    UserStatus.ACTIVE.value,
                ),
            )
            row = await cur.fetchone()
    action = "created" if row["inserted"] else "reset"
    return str(row["id"]), action, str(row["role"])


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse_args(argv)
    email = _validated_email(args.email)
    password = _validated_password(args.password)

    # psycopg's async connections need a selector loop; the default Proactor loop
    # on Windows raises "Psycopg cannot use the 'ProactorEventLoop'" on connect.
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    try:
        user_id, action, role = asyncio.run(_upsert_admin(email, args.name, password))
    except psycopg.Error as exc:
        print(f"[FAIL] Could not write the account: {exc}", file=sys.stderr)
        return 1

    print(f"[OK] Administrator {action}: {email} (id={user_id}, role={role})")
    print("     Sign in at POST /api/v1/auth/login; change this password from the profile page.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

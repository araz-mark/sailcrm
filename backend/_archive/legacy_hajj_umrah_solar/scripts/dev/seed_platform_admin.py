#!/usr/bin/env python
"""Seed the platform SuperAdmin account used by the platform console.

The console replaces public self-service signup, so nothing in the product can
create the first SuperAdmin. Run this script once per database:

    python backend/scripts/dev/seed_platform_admin.py \
        --email superadmin@example.com --password 'StrongPass123!'

It creates (idempotently):

* the reserved ``platform`` tenant, which is excluded from the tenant directory
  and exempt from subscription expiry checks at login;
* a lifetime premium subscription for that tenant;
* the SuperAdmin user (``role = 'SuperAdmin'``, already email-verified).

Re-running the script updates the existing SuperAdmin password so a forgotten
credential can be reset without touching the database by hand.

Environment overrides: PLATFORM_ADMIN_EMAIL, PLATFORM_ADMIN_PASSWORD,
PLATFORM_ADMIN_NAME.
"""

import argparse
import asyncio
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

# APP_ENVIRONMENT decides which env file the config layer loads.
os.environ.setdefault("APP_ENVIRONMENT", "development")

PROJECT_ROOT = Path(__file__).resolve().parents[3]
for _path in (str(PROJECT_ROOT), str(PROJECT_ROOT / "backend")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from backend.libs.common.utils import SecurityUtils  # noqa: E402
from backend.libs.db.connection import close_database_connection, get_db_connection  # noqa: E402
from backend.libs.contracts.models.tenant import (  # noqa: E402
    BillingCycle,
    SubscriptionPlan,
    TenantIndustry,
    TenantStatus,
    UserRole,
)

PLATFORM_TENANT_ID = "platform"
PLATFORM_TENANT_NAME = "Platform Console"

DEFAULT_EMAIL = os.environ.get("PLATFORM_ADMIN_EMAIL", "superadmin@aerosolar.local")
DEFAULT_PASSWORD = os.environ.get("PLATFORM_ADMIN_PASSWORD", "SuperAdmin123!")
DEFAULT_NAME = os.environ.get("PLATFORM_ADMIN_NAME", "Platform Super Admin")

_LIFETIME_YEARS = 20


async def _ensure_platform_tenant(conn, now: datetime) -> bool:
    """Create the reserved platform tenant + subscription. Returns True if created."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT tenant_id FROM tenants WHERE tenant_id = %s LIMIT 1",
            (PLATFORM_TENANT_ID,),
        )
        existing = await cur.fetchone()

    if existing:
        return False

    await conn.execute(
        """
        INSERT INTO tenants
        (id, tenant_id, name, status, tenant_industry, contact_email, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            uuid4(),
            PLATFORM_TENANT_ID,
            PLATFORM_TENANT_NAME,
            TenantStatus.ACTIVE.name,
            TenantIndustry.SOLAR_COMPANIES.value,
            DEFAULT_EMAIL,
            now,
            now,
        ),
    )
    await conn.execute(
        """
        INSERT INTO tenant_subscriptions
        (id, tenant_id, plan, expires_at, billing_cycle, auto_renew, trial_ends_at, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            uuid4(),
            PLATFORM_TENANT_ID,
            SubscriptionPlan.PREMIUM.name,
            now + timedelta(days=365 * _LIFETIME_YEARS),
            BillingCycle.LIFETIME.name,
            False,
            None,
            now,
            now,
        ),
    )
    return True


async def _upsert_superadmin(conn, email: str, password: str, name: str) -> str:
    """Create or refresh the SuperAdmin user. Returns 'created' or 'updated'."""
    password_hash = SecurityUtils.hash_password(password)

    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT id FROM users WHERE lower(email) = lower(%s) LIMIT 1",
            (email,),
        )
        existing = await cur.fetchone()

    if existing:
        await conn.execute(
            """
            UPDATE users
            SET tenant_id = %s,
                password_hash = %s,
                name = %s,
                role = %s,
                is_primary_admin = TRUE,
                status = 'active',
                email_verified_at = COALESCE(email_verified_at, %s),
                updated_at = %s
            WHERE id = %s
            """,
            (
                PLATFORM_TENANT_ID,
                password_hash,
                name,
                UserRole.SUPERADMIN.value,
                datetime.utcnow(),
                datetime.utcnow(),
                existing["id"],
            ),
        )
        return "updated"

    await conn.execute(
        """
        INSERT INTO users
        (id, tenant_id, email, password_hash, name, role, is_primary_admin, status,
         email_verified_at, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            uuid4(),
            PLATFORM_TENANT_ID,
            email,
            password_hash,
            name,
            UserRole.SUPERADMIN.value,
            True,
            "active",
            datetime.utcnow(),
            datetime.utcnow(),
            datetime.utcnow(),
        ),
    )
    return "created"


async def seed(email: str, password: str, name: str) -> None:
    email = email.strip().lower()
    now = datetime.utcnow()

    async with get_db_connection(PLATFORM_TENANT_ID) as conn:
        tenant_created = await _ensure_platform_tenant(conn, now)
        user_action = await _upsert_superadmin(conn, email, password, name)
        await conn.commit()

    print()
    print("Platform SuperAdmin ready")
    print(f"  tenant : {PLATFORM_TENANT_ID} ({'created' if tenant_created else 'existing'})")
    print(f"  user   : {email} ({user_action})")
    print(f"  name   : {name}")
    print("  sign in at http://localhost:5173/login")
    print()


async def run(email: str, password: str, name: str) -> None:
    """Seed inside a single event loop, then release the connection pool."""
    try:
        await seed(email, password, name)
    finally:
        try:
            await close_database_connection()
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed the platform SuperAdmin account")
    parser.add_argument("--email", default=DEFAULT_EMAIL, help="SuperAdmin email")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="SuperAdmin password")
    parser.add_argument("--name", default=DEFAULT_NAME, help="SuperAdmin display name")
    args = parser.parse_args()

    try:
        asyncio.run(run(args.email, args.password, args.name))
    except Exception as exc:  # noqa: BLE001 - surfaced to the operator
        print(f"\n[FAILED] {type(exc).__name__}: {exc}\n", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

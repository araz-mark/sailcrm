"""Enforce global identity uniqueness for tenants and users

Revision ID: s8t9u0v1w2x3
Revises: q2r3s4t5u6v7
Create Date: 2026-11-01

Registration derives the whole workspace from the email address (``login_user``
resolves ``tenant_id`` from the first matching ``users`` row), and
``register_user`` is meant to refuse a second workspace for the same
organisation. Both rules only existed in Python, checked over a connection
opened without tenant context (``get_db_connection(None)``). The RLS policies
from c3d4e5f6a7b8 hide every row owned by another tenant on that connection, so
the checks silently passed and duplicate sign-ups created duplicate tenants.

Moving the rules into Postgres makes them authoritative regardless of the role
the application connects with:

* ``users.email``                    - one account per email across all tenants
* ``tenants.name``                   - no two workspaces with the same org name
* ``tenants.tenant_id``              - already UNIQUE (543a41a19161)
* ``tenant_subscriptions.tenant_id`` - one subscription per tenant, so the
  ``LEFT JOIN tenant_subscriptions`` in the auth queries can never fan out

``auth_service`` and ``user_service`` translate these violations into HTTP 409.
"""

from alembic import op


revision = "s8t9u0v1w2x3"
down_revision = "q2r3s4t5u6v7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Email comparison is case-insensitive throughout the auth flow
    # (``lower(email) = lower(%s)``), so the uniqueness rule is on the
    # normalised value. This index also serves the cross-tenant lookup in
    # ``login_user`` / ``request_password_reset``.
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email_lower "
        "ON users (lower(email));"
    )

    # Tenant-scoped user queries (login with an explicit tenant, resend
    # verification, password reset) filter on both columns.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_users_tenant_email "
        "ON users (tenant_id, email);"
    )

    # Workspace display name: stops the same organisation from registering a
    # second tenant under another email address. Partial on purpose: a blank
    # name must not reserve the empty string for every future workspace.
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_tenants_name_lower "
        "ON tenants (lower(btrim(name))) "
        "WHERE btrim(name) <> '';"
    )

    # Guarantees a single subscription row per tenant. ``tenant_context.py``
    # already reads with ``ORDER BY created_at DESC LIMIT 1`` to work around
    # duplicates; this removes that failure mode entirely.
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_tenant_subscriptions_tenant_id "
        "ON tenant_subscriptions (tenant_id);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_tenant_subscriptions_tenant_id;")
    op.execute("DROP INDEX IF EXISTS uq_tenants_name_lower;")
    op.execute("DROP INDEX IF EXISTS ix_users_tenant_email;")
    op.execute("DROP INDEX IF EXISTS uq_users_email_lower;")

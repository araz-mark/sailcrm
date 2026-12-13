"""Platform (Super Admin) cross-tenant access policies

Revision ID: u6v7w8x9y0z1
Revises: t0u1v2w3x4y5
Create Date: 2026-11-01

The platform console lets a SuperAdmin list, provision and edit every tenant, so
it must read across tenant boundaries. Instead of widening the existing
per-tenant policies, this revision adds a *permissive* policy to the tenant
scoped tables that only matches when the session context is the reserved
``platform`` tenant id:

    current_setting('app.current_tenant_id', true) = 'platform'

PostgreSQL ORs permissive policies together, so ordinary tenants keep their
``app.current_tenant_id`` isolation untouched and the platform context is the
only session that can see every row.

All DDL is guarded with ``to_regclass`` so the revision is a no-op on a database
where one of the tables has not been created yet.
"""

from alembic import op


revision = "u6v7w8x9y0z1"
down_revision = "t0u1v2w3x4y5"
branch_labels = None
depends_on = None

PLATFORM_TENANT_ID = "platform"

# table name -> policy name
POLICIES = {
    "tenants": "platform_admin_tenants_policy",
    "tenant_subscriptions": "platform_admin_subscriptions_policy",
    "users": "platform_admin_users_policy",
    "email_verification_tokens": "platform_admin_email_tokens_policy",
}


def _policy_predicate() -> str:
    return (
        "tenant_id = current_setting('app.current_tenant_id', true) "
        f"OR current_setting('app.current_tenant_id', true) = '{PLATFORM_TENANT_ID}'"
    )


def upgrade() -> None:
    for table, policy in POLICIES.items():
        op.execute(
            f"""
            DO $do$
            BEGIN
                IF to_regclass('{table}') IS NULL THEN
                    RAISE NOTICE '{table} not found, skipping platform policy';
                    RETURN;
                END IF;

                EXECUTE 'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY';
                EXECUTE 'DROP POLICY IF EXISTS {policy} ON {table}';
                EXECUTE $policy$CREATE POLICY {policy} ON {table}
                        AS PERMISSIVE FOR ALL TO PUBLIC
                        USING ({_policy_predicate()})
                        WITH CHECK ({_policy_predicate()})$policy$;
            END $do$;
            """
        )

    print("[OK] Platform (SuperAdmin) RLS policies created successfully")


def downgrade() -> None:
    for table, policy in POLICIES.items():
        op.execute(
            f"""
            DO $do$
            BEGIN
                IF to_regclass('{table}') IS NULL THEN
                    RETURN;
                END IF;

                EXECUTE 'DROP POLICY IF EXISTS {policy} ON {table}';
            END $do$;
            """
        )

    print("[OK] Platform (SuperAdmin) RLS policies removed successfully")

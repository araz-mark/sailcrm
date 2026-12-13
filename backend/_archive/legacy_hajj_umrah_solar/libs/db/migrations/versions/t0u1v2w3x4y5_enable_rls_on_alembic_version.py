"""Enable RLS on alembic_version

Revision ID: t0u1v2w3x4y5
Revises: s8t9u0v1w2x3
Create Date: 2026-11-01

Alembic creates ``alembic_version`` itself (outside the migration set), so it
never received the RLS policies added in c3d4e5f6a7b8. Supabase's security
advisor flags every table in the exposed ``public`` schema that has RLS
disabled, which is the warning this revision silences.

The table only stores the current revision id and has no tenant column, so a
tenant-scoped predicate makes no sense. Instead the policy is a restrictive
deny for every non-owner role: PostgREST/anon cannot read the migration state,
while alembic keeps working because it connects as the table owner, and table
owners bypass RLS unless ``FORCE ROW LEVEL SECURITY`` is set.

The DDL is wrapped in ``to_regclass`` guards so the revision is a no-op on a
database where the version table lives elsewhere (custom ``version_table`` / schema).
"""

from alembic import op


revision = "t0u1v2w3x4y5"
down_revision = "s8t9u0v1w2x3"
branch_labels = None
depends_on = None

POLICY_NAME = "alembic_version_no_client_access"


def upgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF to_regclass('alembic_version') IS NULL THEN
                RAISE NOTICE 'alembic_version not found, skipping RLS setup';
                RETURN;
            END IF;

            EXECUTE 'ALTER TABLE alembic_version ENABLE ROW LEVEL SECURITY';
            EXECUTE 'DROP POLICY IF EXISTS {POLICY_NAME} ON alembic_version';
            EXECUTE 'CREATE POLICY {POLICY_NAME} ON alembic_version '
                    'AS RESTRICTIVE FOR ALL TO PUBLIC '
                    'USING (false) WITH CHECK (false)';
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF to_regclass('alembic_version') IS NULL THEN
                RETURN;
            END IF;

            EXECUTE 'DROP POLICY IF EXISTS {POLICY_NAME} ON alembic_version';
            EXECUTE 'ALTER TABLE alembic_version DISABLE ROW LEVEL SECURITY';
        END $$;
        """
    )

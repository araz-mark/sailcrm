"""Footer newsletter signups get their own table.

A signup is not an enquiry: nothing replies to it and it never enters the lead
pipeline, so it must not occupy ``form_submissions``. The table is keyed by the
normalised address so a repeat signup refreshes the ticked interests instead of
stacking rows.

Supabase posture is the same as every other public table: RLS on, no policy for
``anon``/``authenticated``, one explicit ``service_role`` policy. The API
connects as the owner and writes only through the public intake route.

Revision ID: 0008_newsletter_subscribers
Revises: 0007_lead_sources
Create Date: 2026-11-20
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008_newsletter_subscribers"
down_revision = "0007_lead_sources"
branch_labels = None
depends_on = None


def _deny_by_default_rls(table: str) -> None:
    """Close a new public table to Supabase's ``anon``/``authenticated`` roles.

    Same posture as ``0002_form_submissions``, ``0006_lead_stages`` and
    ``0007_lead_sources``: RLS on, no policy for the public roles (the API
    connects as the table owner and authenticates staff itself), and one
    explicit ``service_role`` policy so the "RLS enabled, no policy" lint stays
    quiet.
    """
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                EXECUTE 'REVOKE ALL ON TABLE {table} FROM anon';
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                EXECUTE 'REVOKE ALL ON TABLE {table} FROM authenticated';
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                EXECUTE 'CREATE POLICY {table}_service_role_all ON {table} '
                        'FOR ALL TO service_role USING (true) WITH CHECK (true)';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    op.create_table(
        "newsletter_subscribers",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        # Normalised before the write (trimmed, lower-cased) so the unique
        # constraint is what de-duplicates a repeat signup.
        sa.Column("email", sa.String(length=255), nullable=False),
        # Slugs of the interest checkboxes, i.e. the same vocabulary as
        # ``form_submissions.sector``.
        sa.Column(
            "sectors",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
            comment="Interest slugs ticked in the footer, e.g. {medical-gp,dental}.",
        ),
        sa.Column(
            "source_page",
            sa.String(length=255),
            nullable=False,
            comment="Server-rendered page path, e.g. /insights/",
        ),
        sa.Column("page_url", sa.Text(), nullable=True),
        sa.Column("referrer", sa.Text(), nullable=True),
        sa.Column(
            "honeypot_filled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("client_ip_hash", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=400), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
            comment="Bumped when a repeat signup changes the ticked interests.",
        ),
        sa.UniqueConstraint("email", name="uq_newsletter_subscribers_email"),
    )
    # Staff read the list newest-first; Postgres satisfies ORDER BY DESC with a
    # backwards scan of the ascending index.
    op.create_index(
        "ix_newsletter_subscribers_created_at_id",
        "newsletter_subscribers",
        ["created_at", "id"],
    )

    # ``set_updated_at()`` comes from ``0001_baseline`` and is recreated by the
    # revisions that use it so each one stands on its own.
    op.execute(
        """
        CREATE TRIGGER newsletter_subscribers_set_updated_at
        BEFORE UPDATE ON newsletter_subscribers
        FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        """
    )
    _deny_by_default_rls("newsletter_subscribers")


def downgrade() -> None:
    op.drop_index(
        "ix_newsletter_subscribers_created_at_id", table_name="newsletter_subscribers"
    )
    op.drop_table("newsletter_subscribers")

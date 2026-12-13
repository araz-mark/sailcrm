"""Website form intake — submissions and their lead records.

Creates exactly what ``backend.libs.contracts.models.form_submission`` and
``backend.libs.contracts.models.lead`` describe:

* ``leadstatus`` enum — new / contacted / qualified / won / lost / spam
* ``form_submissions`` — append-only evidence of what the browser posted
* ``leads`` — the mutable pipeline row, one per submission (unique FK)
* indexes — newest-first paging for both tables, the form/source/status
  filters, a b-tree on the normalised telephone, and trigram GIN indexes
  behind the dashboard's ``ILIKE '%term%'`` search
* ``leads_set_updated_at`` — reuses ``set_updated_at()`` from the baseline
* row level security — deny-by-default, same posture as ``users``

Revision ID: 0002_form_submissions
Revises: 0001_baseline
Create Date: 2026-11-18
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_form_submissions"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

# Bound to the type created below; ``create_type=False`` keeps create_table
# from emitting a second CREATE TYPE.
_LEAD_STATUS = postgresql.ENUM(
    "new", "contacted", "qualified", "won", "lost", "spam",
    name="leadstatus",
    create_type=False,
)


def _deny_by_default_rls(table: str) -> None:
    """Close a new public table to Supabase's ``anon``/``authenticated`` roles.

    The API connects as the table owner and authenticates staff itself, so no
    policy is granted to those roles at all. ``service_role`` gets an explicit
    policy even though it bypasses RLS, which documents server-side access and
    silences the "RLS enabled, no policy" lint.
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
    _LEAD_STATUS.create(op.get_bind(), checkfirst=True)

    # --- Append-only submission evidence -----------------------------------
    op.create_table(
        "form_submissions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("form_key", sa.String(length=40), nullable=False),
        sa.Column("source_page", sa.String(length=255), nullable=False),
        sa.Column("page_url", sa.Text(), nullable=True),
        sa.Column("referrer", sa.Text(), nullable=True),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("telephone", sa.String(length=32), nullable=True),
        sa.Column("telephone_raw", sa.String(length=40), nullable=True),
        # Optional by design: neither form requires a practice name.
        sa.Column("practice_name", sa.String(length=150), nullable=True),
        sa.Column("sector", sa.String(length=40), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column(
            "services",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column(
            "extra",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "honeypot_filled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("submitted_in_ms", sa.Integer(), nullable=True),
        sa.Column("client_ip_hash", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=400), nullable=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        # A retried POST must not become a second lead.
        sa.UniqueConstraint("idempotency_key", name="uq_form_submissions_idempotency_key"),
    )

    # Dashboard paging: newest first, optionally filtered by form or page.
    # Ascending composite indexes ending in (created_at, id) — Postgres serves
    # the requested DESC ordering with a backwards scan.
    op.create_index(
        "ix_form_submissions_created_at_id",
        "form_submissions",
        ["created_at", "id"],
    )
    op.create_index(
        "ix_form_submissions_form_key_created_at",
        "form_submissions",
        ["form_key", "created_at", "id"],
    )
    op.create_index(
        "ix_form_submissions_source_page_created_at",
        "form_submissions",
        ["source_page", "created_at", "id"],
    )
    # Exact lookup on the normalised number ("have we spoken to this person?").
    op.create_index(
        "ix_form_submissions_telephone",
        "form_submissions",
        ["telephone"],
    )

    # The dashboard searches ``email/first_name/last_name ILIKE '%term%'``.
    # No b-tree can serve a leading wildcard, so each column gets a trigram GIN
    # index and Postgres bitmap-ORs the branches. ``gin_trgm_ops`` lives in
    # whichever schema holds the extension, so it is read back rather than
    # assumed (Supabase installs into ``extensions``).
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'extensions') THEN
                EXECUTE 'CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA extensions';
                EXECUTE 'ALTER EXTENSION pg_trgm SET SCHEMA extensions';
            ELSE
                EXECUTE 'CREATE EXTENSION IF NOT EXISTS pg_trgm';
            END IF;
        END
        $$;
        """
    )
    op.execute(
        """
        DO $$
        DECLARE
            trgm_schema text;
        BEGIN
            SELECT n.nspname INTO trgm_schema
            FROM pg_extension e
            JOIN pg_namespace n ON n.oid = e.extnamespace
            WHERE e.extname = 'pg_trgm';

            IF trgm_schema IS NULL THEN
                RAISE EXCEPTION 'pg_trgm is required for the submission search indexes';
            END IF;

            EXECUTE format(
                'CREATE INDEX ix_form_submissions_email_trgm '
                'ON form_submissions USING gin (email %I.gin_trgm_ops)',
                trgm_schema
            );
            EXECUTE format(
                'CREATE INDEX ix_form_submissions_first_name_trgm '
                'ON form_submissions USING gin (first_name %I.gin_trgm_ops)',
                trgm_schema
            );
            EXECUTE format(
                'CREATE INDEX ix_form_submissions_last_name_trgm '
                'ON form_submissions USING gin (last_name %I.gin_trgm_ops)',
                trgm_schema
            );
        END
        $$;
        """
    )

    # --- Pipeline row -------------------------------------------------------
    op.create_table(
        "leads",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "submission_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("form_submissions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "status",
            _LEAD_STATUS,
            nullable=False,
            server_default=sa.text("'new'::leadstatus"),
        ),
        sa.Column(
            "assigned_to",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        # Denormalised from the submission: every dashboard list sorts or
        # filters on these, and they never change.
        sa.Column("form_key", sa.String(length=40), nullable=False),
        sa.Column("source_page", sa.String(length=255), nullable=False),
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
        ),
        # One lead per submission.
        sa.UniqueConstraint("submission_id", name="uq_leads_submission_id"),
    )

    op.create_index(
        "ix_leads_status_created_at",
        "leads",
        ["status", "created_at", "id"],
    )
    op.create_index(
        "ix_leads_source_page_created_at",
        "leads",
        ["source_page", "created_at", "id"],
    )
    op.create_index(
        "ix_leads_assigned_to_created_at",
        "leads",
        ["assigned_to", "created_at", "id"],
    )

    # --- Triggers and security ---------------------------------------------
    # ``set_updated_at()`` was created by ``0001_baseline``; recreated here so
    # this revision stands on its own if the baseline is ever squashed.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
        BEGIN
            NEW.updated_at := now();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER leads_set_updated_at
        BEFORE UPDATE ON leads
        FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        """
    )

    # Enquiries are personal data: same deny-by-default posture as ``users``.
    _deny_by_default_rls("form_submissions")
    _deny_by_default_rls("leads")


def downgrade() -> None:
    # ``leads`` references ``form_submissions``, so it goes first. Dropping a
    # table removes its indexes, trigger and policies with it.
    op.execute("DROP TRIGGER IF EXISTS leads_set_updated_at ON leads")
    op.drop_table("leads")
    op.drop_table("form_submissions")
    _LEAD_STATUS.drop(op.get_bind(), checkfirst=True)
    # ``pg_trgm`` stays installed: the baseline's ``users`` indexes use it.

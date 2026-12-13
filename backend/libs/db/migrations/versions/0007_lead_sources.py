"""Marketing sources become data: ``lead_sources`` plus a nullable ``leads.source``.

"Where did this enquiry come from" is the company's own list ("Google Ads",
"Facebook ads", "SEO website", …), so it lives in a table staff fill from
Settings → Sources rather than a fixed enum. The table is deliberately created
**empty**: no seed rows, because the list is an answer only the company can
give.

``leads.source`` stores the source's immutable ``slug`` — a text reference
rather than an id, so list/filter queries stay join-free and match how
``leads.stage`` points at ``lead_stages``. It is nullable because intake stores
an enquiry before anyone classifies it, and the picker starts with nothing to
choose from.

The old ``source`` column held the acquisition channel with a hardcoded
``'website'`` default and was never read by the API. It is renamed to
``channel`` so that recorded value survives unchanged: the channel answers "how
did the form arrive", the source answers "which campaign brought the visitor".

Revision ID: 0007_lead_sources
Revises: 0006_lead_stages
Create Date: 2026-11-20
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007_lead_sources"
down_revision = "0006_lead_stages"
branch_labels = None
depends_on = None


def _deny_by_default_rls(table: str) -> None:
    """Close a new public table to Supabase's ``anon``/``authenticated`` roles.

    Same posture as ``0002_form_submissions`` and ``0006_lead_stages``: RLS on,
    no policy for the public roles (the API connects as the table owner and
    authenticates staff itself), and one explicit ``service_role`` policy so
    the "RLS enabled, no policy" lint stays quiet.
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
        "lead_sources",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        # Derived from the name at creation and never edited: ``leads.source``
        # stores it, so a rename must not rewrite stored leads.
        sa.Column("slug", sa.String(length=60), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column(
            "position",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="0-based order of the source inside the dropdown.",
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
            comment="Hidden sources keep their leads but leave the dropdowns.",
        ),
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
        sa.UniqueConstraint("slug", name="uq_lead_sources_slug"),
        sa.UniqueConstraint("name", name="uq_lead_sources_name"),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_lead_sources_name_not_blank"),
        sa.CheckConstraint("position >= 0", name="ck_lead_sources_position"),
    )
    # Sources are read in display order, so position leads the index.
    op.create_index("ix_lead_sources_position", "lead_sources", ["position", "id"])

    # ``set_updated_at()`` comes from ``0001_baseline``; recreated by
    # ``0002_form_submissions`` so each revision stands on its own.
    op.execute(
        """
        CREATE TRIGGER lead_sources_set_updated_at
        BEFORE UPDATE ON lead_sources
        FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        """
    )
    _deny_by_default_rls("lead_sources")

    # --- leads: the old open string keeps its values as ``channel`` --------
    op.alter_column("leads", "source", new_column_name="channel")
    op.execute("ALTER INDEX ix_leads_source_created_at RENAME TO ix_leads_channel_created_at")

    # --- leads.source: nullable slug of a staff-managed source -------------
    op.add_column(
        "leads",
        sa.Column(
            "source",
            sa.String(length=60),
            nullable=True,
            comment="Slug of a row in lead_sources; empty until staff classify the lead.",
        ),
    )
    op.create_foreign_key(
        "fk_leads_source_lead_sources",
        "leads",
        "lead_sources",
        ["source"],
        ["slug"],
        onupdate="CASCADE",
        ondelete="RESTRICT",
    )
    op.create_index("ix_leads_source_created_at", "leads", ["source", "created_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_leads_source_created_at", table_name="leads")
    op.drop_constraint("fk_leads_source_lead_sources", "leads", type_="foreignkey")
    # The chosen source is not carried back: the pre-0007 column was the
    # acquisition channel, which ``channel`` still holds verbatim.
    op.drop_column("leads", "source")

    op.execute("ALTER INDEX ix_leads_channel_created_at RENAME TO ix_leads_source_created_at")
    op.alter_column("leads", "channel", new_column_name="source")

    op.drop_table("lead_sources")

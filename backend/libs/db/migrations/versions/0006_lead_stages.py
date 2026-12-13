"""Lead stages become data: ``lead_stages`` table plus a text ``leads.stage``.

The pipeline used to be a fixed Postgres enum (``leadstage``), so adding a step
("Email sent", "Meeting booked") needed a migration. Stages now live in
``lead_stages``, ordered by ``position``, and ``leads.stage`` stores the stage's
immutable ``slug`` — a text reference rather than an id, so every existing
list/filter query keeps working without a join.

The seven enum values are seeded as the built-in stages in their current order.
Their slugs carry behaviour elsewhere in the system: intake files enquiries
under ``new`` or ``spam``, the lead service stamps ``won_at`` / ``cold_lead_at``
on those two, and the default submissions list hides ``spam``.

Revision ID: 0006_lead_stages
Revises: 0005_website_tracking
Create Date: 2026-11-19
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0006_lead_stages"
down_revision = "0005_website_tracking"
branch_labels = None
depends_on = None

# Recreated by ``downgrade``; ``create_type=False`` keeps the column addition
# from emitting a second CREATE TYPE.
_LEAD_STAGE = postgresql.ENUM(
    "new", "contacted", "qualified", "won", "lost", "cold_lead", "spam",
    name="leadstage",
    create_type=False,
)

# Seeded in this order. The slugs match the enum values the column held, so the
# backfill is a cast and every stored lead keeps its stage.
_BUILT_IN_STAGES = (
    ("new", "New", 0),
    ("contacted", "Contacted", 1),
    ("qualified", "Qualified", 2),
    ("won", "Won", 3),
    ("lost", "Lost", 4),
    ("cold_lead", "Cold lead", 5),
    ("spam", "Spam", 6),
)


def _deny_by_default_rls(table: str) -> None:
    """Close a new public table to Supabase's ``anon``/``authenticated`` roles.

    Same posture as ``0002_form_submissions``: RLS on, no policy for the public
    roles (the API connects as the table owner and authenticates staff
    itself), and one explicit ``service_role`` policy so the "RLS enabled, no
    policy" lint stays quiet.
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
        "lead_stages",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        # Derived from the name at creation and never edited: ``leads.stage``
        # stores it, so a rename must not rewrite stored leads.
        sa.Column("slug", sa.String(length=60), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column(
            "position",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="0-based order of the stage inside the pipeline.",
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
            comment="Hidden stages keep their leads but leave the dropdowns.",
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
        sa.UniqueConstraint("slug", name="uq_lead_stages_slug"),
        sa.UniqueConstraint("name", name="uq_lead_stages_name"),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_lead_stages_name_not_blank"),
        sa.CheckConstraint("position >= 0", name="ck_lead_stages_position"),
    )
    # Stages are read in pipeline order, so position leads the index.
    op.create_index("ix_lead_stages_position", "lead_stages", ["position", "id"])

    op.bulk_insert(
        sa.table(
            "lead_stages",
            sa.column("slug", sa.String),
            sa.column("name", sa.String),
            sa.column("position", sa.Integer),
        ),
        [
            {"slug": slug, "name": name, "position": position}
            for slug, name, position in _BUILT_IN_STAGES
        ],
    )

    # ``set_updated_at()`` comes from ``0001_baseline``; recreated by
    # ``0002_form_submissions`` so each revision stands on its own.
    op.execute(
        """
        CREATE TRIGGER lead_stages_set_updated_at
        BEFORE UPDATE ON lead_stages
        FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        """
    )
    _deny_by_default_rls("lead_stages")

    # --- leads.stage: enum -> stage slug ------------------------------------
    op.add_column("leads", sa.Column("stage_slug", sa.String(length=60), nullable=True))
    op.execute("UPDATE leads SET stage_slug = stage::text")
    op.alter_column(
        "leads",
        "stage_slug",
        nullable=False,
        server_default=sa.text("'new'"),
    )
    op.create_foreign_key(
        "fk_leads_stage_lead_stages",
        "leads",
        "lead_stages",
        ["stage_slug"],
        ["slug"],
        onupdate="CASCADE",
        ondelete="RESTRICT",
    )
    # Dropping the enum column takes its index with it; recreate it on the new
    # column so newest-first paging inside a stage stays index-served.
    op.drop_column("leads", "stage")
    op.alter_column("leads", "stage_slug", new_column_name="stage")
    op.create_index("ix_leads_stage_created_at", "leads", ["stage", "created_at", "id"])

    op.execute("DROP TYPE leadstage")


def downgrade() -> None:
    # Custom stages have no enum value to map onto, so they collapse to
    # ``new`` and the table is dropped: the enum build cannot represent them.
    _LEAD_STAGE.create(op.get_bind(), checkfirst=True)
    allowed = ", ".join(f"'{slug}'" for slug, _name, _position in _BUILT_IN_STAGES)

    op.add_column("leads", sa.Column("stage_enum", _LEAD_STAGE, nullable=True))
    op.execute(
        f"""
        UPDATE leads
        SET stage_enum = CASE
            WHEN stage IN ({allowed}) THEN stage::leadstage
            ELSE 'new'::leadstage
        END
        """
    )
    op.drop_constraint("fk_leads_stage_lead_stages", "leads", type_="foreignkey")
    op.drop_index("ix_leads_stage_created_at", table_name="leads")
    op.drop_column("leads", "stage")
    op.alter_column(
        "leads",
        "stage_enum",
        new_column_name="stage",
        nullable=False,
        server_default=sa.text("'new'::leadstage"),
    )
    op.create_index("ix_leads_stage_created_at", "leads", ["stage", "created_at", "id"])

    op.drop_table("lead_stages")

"""Add the tenant-scoped lead source and pipeline stage lists.

Revision ID: y0z1a2b3c4d5
Revises: x9y0z1a2b3c4
Create Date: 2026-11-08

Every solar installer sources leads differently (website forms, referrals, ad
campaigns, walk-ins) and walks them through its own stages, so neither list can
be a build-time constant. ``lead_sources`` and ``lead_pipeline_stages`` hold
that vocabulary per tenant and are edited from Settings; the lead screens will
read them as their dropdown options.

Both lists are picker sources, not foreign keys: a lead stores the name it was
captured with, so renaming or deleting an option here never rewrites a stored
lead. No starter rows are inserted — a tenant starts with empty lists and adds
its own.

The parked lead-service migrations (``pending_versions``) define a
``lead_source`` / ``lead_pipeline_status`` enum pair; those are untouched and
unapplied, so these tables stay independent of any lead table.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "y0z1a2b3c4d5"
down_revision = "x9y0z1a2b3c4"
branch_labels = None
depends_on = None

# Shared column block: both lists are a tenant-scoped, hideable collection of
# names plus who touched the row last.
_NAME_MAX_LENGTH = 120


def _tenant_option_columns() -> list[sa.Column]:
    """Columns every named lead-option row carries."""
    return [
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=_NAME_MAX_LENGTH), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
            comment="Hidden options stay for stored leads but leave the dropdowns.",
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
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
    ]


def _id_column() -> sa.Column:
    return sa.Column(
        "id",
        UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )


def _tenant_fk() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id"],
        ["tenants.tenant_id"],
        ondelete="CASCADE",
    )


def _create_tenant_isolation_policy(table: str) -> None:
    """Scope every row to the tenant in ``app.current_tenant_id``."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {table}_tenant_isolation_policy ON {table}
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    # Both tables are only ever read through a resolved tenant_id, so forcing
    # the policy cannot hide a legitimate row.
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")


def _drop_tenant_isolation_policy(table: str) -> None:
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


def upgrade() -> None:
    op.create_table(
        "lead_sources",
        _id_column(),
        *_tenant_option_columns(),
        _tenant_fk(),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_lead_sources_name_not_blank"),
    )

    # One source name per tenant, case-insensitively. The same index answers the
    # dropdown read (leading tenant_id) in name order.
    op.execute(
        """
        CREATE UNIQUE INDEX uq_lead_sources_tenant_name
        ON lead_sources (tenant_id, lower(name));
        """
    )
    op.create_index(
        "ix_lead_sources_tenant_active",
        "lead_sources",
        ["tenant_id", "is_active"],
    )

    op.create_table(
        "lead_pipeline_stages",
        _id_column(),
        *_tenant_option_columns(),
        sa.Column(
            "position",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="0-based order of the stage inside the tenant's pipeline.",
        ),
        _tenant_fk(),
        sa.CheckConstraint(
            "btrim(name) <> ''",
            name="ck_lead_pipeline_stages_name_not_blank",
        ),
        sa.CheckConstraint("position >= 0", name="ck_lead_pipeline_stages_position"),
    )

    op.execute(
        """
        CREATE UNIQUE INDEX uq_lead_pipeline_stages_tenant_name
        ON lead_pipeline_stages (tenant_id, lower(name));
        """
    )
    # Stages are read in pipeline order, so the position is part of the lookup.
    op.create_index(
        "ix_lead_pipeline_stages_tenant_position",
        "lead_pipeline_stages",
        ["tenant_id", "position"],
    )
    op.create_index(
        "ix_lead_pipeline_stages_tenant_active",
        "lead_pipeline_stages",
        ["tenant_id", "is_active"],
    )

    _create_tenant_isolation_policy("lead_sources")
    _create_tenant_isolation_policy("lead_pipeline_stages")


def downgrade() -> None:
    _drop_tenant_isolation_policy("lead_pipeline_stages")
    op.drop_index("ix_lead_pipeline_stages_tenant_active", "lead_pipeline_stages")
    op.drop_index("ix_lead_pipeline_stages_tenant_position", "lead_pipeline_stages")
    op.execute("DROP INDEX IF EXISTS uq_lead_pipeline_stages_tenant_name;")
    op.drop_table("lead_pipeline_stages")

    _drop_tenant_isolation_policy("lead_sources")
    op.drop_index("ix_lead_sources_tenant_active", "lead_sources")
    op.execute("DROP INDEX IF EXISTS uq_lead_sources_tenant_name;")
    op.drop_table("lead_sources")

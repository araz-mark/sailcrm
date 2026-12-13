"""Add branch service-area cities.

Revision ID: z1a2b3c4d5e7
Revises: y0z1a2b3c4d5

Split out of the parked ``d5e6f7g8h9i0`` revision, which also altered the
``leads`` table. The branches service already reads and writes
``branch_service_cities``, so the table has to exist on the current baseline
even though lead routing is parked.

Create Date: 2026-11-08

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "z1a2b3c4d5e7"
down_revision = "y0z1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "branch_service_cities",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("branch_id", UUID(as_uuid=True), nullable=False),
        sa.Column("city_name", sa.String(length=120), nullable=False),
        sa.Column("city_normalized", sa.String(length=120), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["branch_id"],
            ["branches.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "city_normalized",
            name="uq_branch_service_cities_tenant_city",
        ),
    )

    op.create_index(
        "ix_branch_service_cities_tenant_branch",
        "branch_service_cities",
        ["tenant_id", "branch_id"],
    )
    op.create_index(
        "ix_branch_service_cities_lookup",
        "branch_service_cities",
        ["tenant_id", "city_normalized"],
    )

    op.execute("ALTER TABLE branch_service_cities ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY branch_service_cities_tenant_isolation_policy
        ON branch_service_cities
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS branch_service_cities_tenant_isolation_policy "
        "ON branch_service_cities;"
    )
    op.execute("ALTER TABLE branch_service_cities DISABLE ROW LEVEL SECURITY;")
    op.drop_index("ix_branch_service_cities_lookup", "branch_service_cities")
    op.drop_index("ix_branch_service_cities_tenant_branch", "branch_service_cities")
    op.drop_table("branch_service_cities")

"""Add tenant_company_settings for tenant branding and company profile

Revision ID: f8a9b0c1d2e3
Revises: e5f6a7b8c9d0
Create Date: 2026-05-18

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "f8a9b0c1d2e3"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_company_settings",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("company_name", sa.String(length=255), nullable=True),
        sa.Column("primary_color", sa.String(length=32), nullable=True),
        sa.Column("logo_url", sa.String(length=2048), nullable=True),
        sa.Column("company_phone", sa.String(length=50), nullable=True),
        sa.Column("company_email", sa.String(length=255), nullable=True),
        sa.Column("company_address", sa.String(length=512), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=True,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=True,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("tenant_id", name="uq_tenant_company_settings_tenant_id"),
    )

    op.create_index(
        "ix_tenant_company_settings_primary_color",
        "tenant_company_settings",
        ["primary_color"],
        postgresql_where=sa.text("primary_color IS NOT NULL"),
    )

    op.create_index(
        "ix_tenant_company_settings_logo_url",
        "tenant_company_settings",
        ["logo_url"],
        postgresql_where=sa.text("logo_url IS NOT NULL"),
    )

    op.execute("ALTER TABLE tenant_company_settings ENABLE ROW LEVEL SECURITY;")

    op.execute(
        """
        CREATE POLICY tenant_company_settings_isolation_policy ON tenant_company_settings
        FOR ALL
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
        )
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
        );
        """
    )

    op.execute("GRANT ALL ON tenant_company_settings TO postgres;")


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS tenant_company_settings_isolation_policy ON tenant_company_settings;"
    )
    op.execute("ALTER TABLE tenant_company_settings DISABLE ROW LEVEL SECURITY;")
    op.drop_index(
        "ix_tenant_company_settings_logo_url",
        table_name="tenant_company_settings",
    )
    op.drop_index(
        "ix_tenant_company_settings_primary_color",
        table_name="tenant_company_settings",
    )
    op.drop_table("tenant_company_settings")

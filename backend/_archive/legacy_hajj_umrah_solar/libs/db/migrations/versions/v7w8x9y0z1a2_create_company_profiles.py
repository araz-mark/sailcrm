"""Add company_profiles for the tenant company identity.

Revision ID: v7w8x9y0z1a2
Revises: u6v7w8x9y0z1
Create Date: 2026-11-06

One row per tenant holding what the company prints on proposals, invoices and
shared documents: display name, legal name, contact details, website, address,
default currency and logo.

``name`` / ``email`` / ``phone`` are nullable at the database level because a
tenant may upload its logo before the profile is saved for the first time; the
API layer still requires them whenever the profile is written.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "v7w8x9y0z1a2"
down_revision = "u6v7w8x9y0z1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "company_profiles",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("legal_name", sa.String(length=255), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("phone", sa.String(length=50), nullable=True),
        sa.Column("website", sa.String(length=2048), nullable=True),
        sa.Column("address", sa.String(length=512), nullable=True),
        sa.Column(
            "currency",
            sa.String(length=3),
            nullable=False,
            server_default=sa.text("'USD'"),
        ),
        sa.Column("logo_url", sa.String(length=2048), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("tenant_id", name="uq_company_profiles_tenant_id"),
        sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_company_profiles_currency_format",
        ),
    )

    op.execute("ALTER TABLE company_profiles ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY company_profiles_tenant_isolation_policy ON company_profiles
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    # The application connects as the table owner (postgres role), and owners
    # bypass RLS unless it is forced. Every reader of this table (settings,
    # invoices) resolves tenant_id first, so forcing the policy is safe.
    op.execute("ALTER TABLE company_profiles FORCE ROW LEVEL SECURITY;")


def downgrade() -> None:
    op.execute("ALTER TABLE company_profiles NO FORCE ROW LEVEL SECURITY;")
    op.execute(
        "DROP POLICY IF EXISTS company_profiles_tenant_isolation_policy ON company_profiles;"
    )
    op.execute("ALTER TABLE company_profiles DISABLE ROW LEVEL SECURITY;")
    op.drop_table("company_profiles")

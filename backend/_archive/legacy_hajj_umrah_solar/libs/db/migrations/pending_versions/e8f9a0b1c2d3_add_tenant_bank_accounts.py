"""Add tenant_bank_accounts for agency receive/payout banks.

Revision ID: e8f9a0b1c2d3
Revises: d7e8f9a0b1c2

Tenant-scoped bank accounts where the agency receives customer payments
and sends vendor payouts. One default account per tenant.

Create Date: 2026-09-10
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "e8f9a0b1c2d3"
down_revision = "d7e8f9a0b1c2"
branch_labels = None
depends_on = None

TABLE = "tenant_bank_accounts"


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("bank_name", sa.String(length=128), nullable=False),
        sa.Column("account_title", sa.String(length=128), nullable=True),
        sa.Column("account_number", sa.String(length=64), nullable=True),
        sa.Column("iban", sa.String(length=34), nullable=True),
        sa.Column(
            "currency",
            sa.String(length=3),
            nullable=False,
            server_default="PKR",
        ),
        sa.Column(
            "is_default",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
        sa.Column(
            "opening_balance",
            sa.Numeric(14, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column("opening_balance_date", sa.Date(), nullable=True),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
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
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint(
            "tenant_id",
            "label",
            name="uq_tenant_bank_accounts_tenant_label",
        ),
        sa.CheckConstraint(
            "opening_balance >= 0",
            name="ck_tenant_bank_accounts_opening_balance_non_negative",
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3",
            name="ck_tenant_bank_accounts_currency_iso",
        ),
    )

    op.create_index("ix_tenant_bank_accounts_tenant_id", TABLE, ["tenant_id"])
    op.create_index(
        "ix_tenant_bank_accounts_tenant_active_label",
        TABLE,
        ["tenant_id", "is_active", "label"],
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_tenant_bank_accounts_one_default
        ON {TABLE} (tenant_id)
        WHERE is_default = true;
        """
    )

    _enable_rls(TABLE)
    op.execute(
        f"""
        CREATE POLICY tenant_bank_accounts_select_policy ON {TABLE}
        FOR SELECT
        USING (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY tenant_bank_accounts_insert_policy ON {TABLE}
        FOR INSERT
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY tenant_bank_accounts_update_policy ON {TABLE}
        FOR UPDATE
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY tenant_bank_accounts_delete_policy ON {TABLE}
        FOR DELETE
        USING (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )


def downgrade() -> None:
    for policy in (
        "tenant_bank_accounts_select_policy",
        "tenant_bank_accounts_insert_policy",
        "tenant_bank_accounts_update_policy",
        "tenant_bank_accounts_delete_policy",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {TABLE};")
    op.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {TABLE} DISABLE ROW LEVEL SECURITY;")

    op.execute(f"DROP INDEX IF EXISTS uq_tenant_bank_accounts_one_default;")
    op.drop_index("ix_tenant_bank_accounts_tenant_active_label", table_name=TABLE)
    op.drop_index("ix_tenant_bank_accounts_tenant_id", table_name=TABLE)
    op.drop_table(TABLE)

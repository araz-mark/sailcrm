"""Add ledger_entries cash book and backfill from invoice payments.

Revision ID: h1i2j3k4l5m6
Revises: g0h1i2j3k4l5

Bank-statement rows posted from confirmed customer receipts (credit / in)
and refunds (debit / out). Vendor payouts reuse the same table later.

Create Date: 2026-09-11
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "h1i2j3k4l5m6"
down_revision = "g0h1i2j3k4l5"
branch_labels = None
depends_on = None

TABLE = "ledger_entries"


def _create_enum(name: str, values: list[str]) -> postgresql.ENUM:
    enum_type = postgresql.ENUM(*values, name=name, create_type=False)
    enum_type.create(op.get_bind(), checkfirst=True)
    return enum_type


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def upgrade() -> None:
    direction = _create_enum("ledger_direction", ["in", "out"])
    counterparty = _create_enum(
        "ledger_counterparty_type",
        ["customer", "vendor", "salesperson", "other"],
    )
    source_type = _create_enum(
        "ledger_source_type",
        ["customer_payment", "vendor_payment", "refund", "adjustment"],
    )

    op.create_table(
        TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("bank_account_id", UUID(as_uuid=True), nullable=True),
        sa.Column("direction", direction, nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column(
            "currency",
            sa.String(length=3),
            nullable=False,
            server_default="PKR",
        ),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "counterparty_type",
            counterparty,
            nullable=False,
            server_default="customer",
        ),
        sa.Column("counterparty_id", UUID(as_uuid=True), nullable=True),
        sa.Column("counterparty_name", sa.String(length=255), nullable=False),
        sa.Column("source_type", source_type, nullable=False),
        sa.Column("source_id", UUID(as_uuid=True), nullable=False),
        sa.Column("invoice_id", UUID(as_uuid=True), nullable=True),
        sa.Column("vendor_invoice_id", UUID(as_uuid=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["bank_account_id"],
            ["tenant_bank_accounts.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "source_type",
            "source_id",
            name="uq_ledger_entries_tenant_source",
        ),
        sa.CheckConstraint("amount > 0", name="ck_ledger_entries_amount_positive"),
        sa.CheckConstraint(
            "char_length(currency) >= 2 AND char_length(currency) <= 3",
            name="ck_ledger_entries_currency_len",
        ),
    )

    op.create_index("ix_ledger_entries_tenant_id", TABLE, ["tenant_id"])
    op.create_index("ix_ledger_entries_bank_account_id", TABLE, ["bank_account_id"])
    op.create_index("ix_ledger_entries_invoice_id", TABLE, ["invoice_id"])
    op.create_index("ix_ledger_entries_occurred_at", TABLE, ["occurred_at"])
    op.create_index(
        "ix_ledger_entries_tenant_bank_occurred",
        TABLE,
        ["tenant_id", "bank_account_id", "occurred_at"],
    )
    op.create_index(
        "ix_ledger_entries_tenant_occurred_id",
        TABLE,
        ["tenant_id", "occurred_at", "id"],
    )

    _enable_rls(TABLE)
    op.execute(
        f"""
        CREATE POLICY ledger_entries_select_policy ON {TABLE}
        FOR SELECT
        USING (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY ledger_entries_insert_policy ON {TABLE}
        FOR INSERT
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY ledger_entries_update_policy ON {TABLE}
        FOR UPDATE
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY ledger_entries_delete_policy ON {TABLE}
        FOR DELETE
        USING (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )

    op.execute(
        f"""
        INSERT INTO {TABLE} (
            tenant_id,
            bank_account_id,
            direction,
            amount,
            currency,
            occurred_at,
            counterparty_type,
            counterparty_id,
            counterparty_name,
            source_type,
            source_id,
            invoice_id,
            description
        )
        SELECT
            p.tenant_id,
            COALESCE(
                p.bank_account_id,
                (
                    SELECT tba.id
                    FROM tenant_bank_accounts tba
                    WHERE tba.tenant_id = p.tenant_id
                      AND p.bank_name IS NOT NULL
                      AND tba.bank_name = p.bank_name
                    ORDER BY tba.is_default DESC, tba.created_at ASC
                    LIMIT 1
                )
            ),
            CASE
                WHEN p.kind::text = 'refund' THEN 'out'::ledger_direction
                ELSE 'in'::ledger_direction
            END,
            p.amount,
            i.currency,
            p.paid_at,
            'customer'::ledger_counterparty_type,
            i.lead_id,
            i.client_name,
            CASE
                WHEN p.kind::text = 'refund' THEN 'refund'::ledger_source_type
                ELSE 'customer_payment'::ledger_source_type
            END,
            p.id,
            i.id,
            'Backfilled from invoice payment'
        FROM invoice_payments p
        JOIN invoices i
          ON i.id = p.invoice_id
         AND i.tenant_id = p.tenant_id
        WHERE p.confirmed IS TRUE
          AND p.amount > 0
        ON CONFLICT (tenant_id, source_type, source_id) DO NOTHING;
        """
    )


def downgrade() -> None:
    for policy in (
        "ledger_entries_select_policy",
        "ledger_entries_insert_policy",
        "ledger_entries_update_policy",
        "ledger_entries_delete_policy",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {TABLE};")
    op.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {TABLE} DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_ledger_entries_tenant_occurred_id", table_name=TABLE)
    op.drop_index("ix_ledger_entries_tenant_bank_occurred", table_name=TABLE)
    op.drop_index("ix_ledger_entries_occurred_at", table_name=TABLE)
    op.drop_index("ix_ledger_entries_invoice_id", table_name=TABLE)
    op.drop_index("ix_ledger_entries_bank_account_id", table_name=TABLE)
    op.drop_index("ix_ledger_entries_tenant_id", table_name=TABLE)
    op.drop_table(TABLE)

    op.execute("DROP TYPE IF EXISTS ledger_source_type;")
    op.execute("DROP TYPE IF EXISTS ledger_counterparty_type;")
    op.execute("DROP TYPE IF EXISTS ledger_direction;")

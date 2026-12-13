"""Add payment_receipts and receipt client document type.

Revision ID: i2j3k4l5m6n7
Revises: h1i2j3k4l5m6

One receipt row per confirmed customer payment (received). PDF metadata links
to ``client_documents`` when the CRM uploads a generated receipt file.

Create Date: 2026-09-15
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "i2j3k4l5m6n7"
down_revision = "h1i2j3k4l5m6"
branch_labels = None
depends_on = None

TABLE = "payment_receipts"


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def upgrade() -> None:
    op.execute("ALTER TYPE clientdocumenttype ADD VALUE IF NOT EXISTS 'receipt'")

    op.create_table(
        TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("receipt_number", sa.String(length=32), nullable=False),
        sa.Column("invoice_id", UUID(as_uuid=True), nullable=False),
        sa.Column("payment_id", UUID(as_uuid=True), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("bank_account_id", UUID(as_uuid=True), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column(
            "currency",
            sa.String(length=3),
            nullable=False,
            server_default="PKR",
        ),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("client_name", sa.String(length=255), nullable=False),
        sa.Column("invoice_document_number", sa.String(length=32), nullable=True),
        sa.Column("invoice_number", sa.String(length=32), nullable=True),
        sa.Column("bank_name", sa.String(length=128), nullable=True),
        sa.Column("payment_method", sa.String(length=16), nullable=True),
        sa.Column("payment_reference", sa.String(length=64), nullable=True),
        sa.Column("client_document_id", UUID(as_uuid=True), nullable=True),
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
            ["invoice_id"],
            ["invoices.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["invoice_payments.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["lead_id"],
            ["leads.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["bank_account_id"],
            ["tenant_bank_accounts.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["client_document_id"],
            ["client_documents.id"],
            ondelete="SET NULL",
        ),
        sa.CheckConstraint("amount > 0", name="ck_payment_receipts_amount_positive"),
        sa.UniqueConstraint(
            "tenant_id",
            "receipt_number",
            name="uq_payment_receipts_tenant_receipt_number",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "payment_id",
            name="uq_payment_receipts_tenant_payment_id",
        ),
    )
    op.create_index(
        "ix_payment_receipts_tenant_received_at",
        TABLE,
        ["tenant_id", "received_at"],
    )
    op.create_index(
        "ix_payment_receipts_tenant_lead",
        TABLE,
        ["tenant_id", "lead_id"],
    )
    op.create_index(
        "ix_payment_receipts_tenant_invoice",
        TABLE,
        ["tenant_id", "invoice_id"],
    )

    _enable_rls(TABLE)
    op.execute(
        f"""
        CREATE POLICY payment_receipts_tenant_isolation_policy ON {TABLE}
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
        """
    )

    op.execute(
        """
        INSERT INTO payment_receipts (
            tenant_id,
            receipt_number,
            invoice_id,
            payment_id,
            lead_id,
            bank_account_id,
            amount,
            currency,
            received_at,
            client_name,
            invoice_document_number,
            invoice_number,
            bank_name,
            payment_method,
            payment_reference
        )
        SELECT
            p.tenant_id,
            'RCP-BF-' || to_char(p.paid_at AT TIME ZONE 'UTC', 'YYYYMMDD') || '-'
                || lpad(
                    row_number() OVER (
                        PARTITION BY p.tenant_id, (p.paid_at AT TIME ZONE 'UTC')::date
                        ORDER BY p.paid_at, p.id
                    )::text,
                    4,
                    '0'
                ),
            p.invoice_id,
            p.id,
            i.lead_id,
            p.bank_account_id,
            p.amount,
            i.currency,
            p.paid_at,
            i.client_name,
            i.document_number,
            i.invoice_number,
            p.bank_name,
            p.method::text,
            p.reference
        FROM invoice_payments p
        JOIN invoices i
            ON i.id = p.invoice_id AND i.tenant_id = p.tenant_id
        WHERE p.confirmed IS TRUE
          AND p.kind::text = 'received'
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS payment_receipts_tenant_isolation_policy ON payment_receipts"
    )
    op.drop_index("ix_payment_receipts_tenant_invoice", table_name=TABLE)
    op.drop_index("ix_payment_receipts_tenant_lead", table_name=TABLE)
    op.drop_index("ix_payment_receipts_tenant_received_at", table_name=TABLE)
    op.drop_table(TABLE)

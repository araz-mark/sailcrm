"""Add payment_vouchers and voucher client document type.

Revision ID: k4l5m6n7o8p9
Revises: j3k4l5m6n7o8

One voucher row per confirmed vendor payout (payment kind). PDF metadata
links to ``client_documents`` when the CRM uploads a generated voucher file.

Create Date: 2026-09-16
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "k4l5m6n7o8p9"
down_revision = "j3k4l5m6n7o8"
branch_labels = None
depends_on = None

TABLE = "payment_vouchers"


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def upgrade() -> None:
    op.execute("ALTER TYPE clientdocumenttype ADD VALUE IF NOT EXISTS 'voucher'")

    op.create_table(
        TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("voucher_number", sa.String(length=32), nullable=False),
        sa.Column("invoice_id", UUID(as_uuid=True), nullable=False),
        sa.Column("payment_id", UUID(as_uuid=True), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("vendor_id", UUID(as_uuid=True), nullable=True),
        sa.Column("bank_account_id", UUID(as_uuid=True), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column(
            "currency",
            sa.String(length=3),
            nullable=False,
            server_default="PKR",
        ),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("vendor_name", sa.String(length=255), nullable=False),
        sa.Column("vendor_contact", sa.String(length=255), nullable=True),
        sa.Column("booking_name", sa.String(length=255), nullable=True),
        sa.Column("invoice_document_number", sa.String(length=32), nullable=True),
        sa.Column("invoice_number", sa.String(length=32), nullable=True),
        sa.Column("bank_name", sa.String(length=128), nullable=True),
        sa.Column("payment_method", sa.String(length=16), nullable=True),
        sa.Column("payment_reference", sa.String(length=64), nullable=True),
        sa.Column(
            "components",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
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
            ["vendor_id"],
            ["vendors.id"],
            ondelete="SET NULL",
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
        sa.CheckConstraint("amount > 0", name="ck_payment_vouchers_amount_positive"),
        sa.UniqueConstraint(
            "tenant_id",
            "voucher_number",
            name="uq_payment_vouchers_tenant_voucher_number",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "payment_id",
            name="uq_payment_vouchers_tenant_payment_id",
        ),
    )
    op.create_index(
        "ix_payment_vouchers_tenant_paid_at",
        TABLE,
        ["tenant_id", "paid_at"],
    )
    op.create_index(
        "ix_payment_vouchers_tenant_lead",
        TABLE,
        ["tenant_id", "lead_id"],
    )
    op.create_index(
        "ix_payment_vouchers_tenant_invoice",
        TABLE,
        ["tenant_id", "invoice_id"],
    )
    op.create_index(
        "ix_payment_vouchers_tenant_vendor",
        TABLE,
        ["tenant_id", "vendor_id"],
    )

    _enable_rls(TABLE)
    op.execute(
        f"""
        CREATE POLICY payment_vouchers_tenant_isolation_policy ON {TABLE}
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true))
        """
    )

    op.execute(
        """
        INSERT INTO payment_vouchers (
            tenant_id,
            voucher_number,
            invoice_id,
            payment_id,
            lead_id,
            vendor_id,
            bank_account_id,
            amount,
            currency,
            paid_at,
            vendor_name,
            booking_name,
            invoice_document_number,
            invoice_number,
            bank_name,
            payment_method,
            payment_reference,
            components
        )
        SELECT
            p.tenant_id,
            'VCH-BF-' || to_char(p.paid_at AT TIME ZONE 'UTC', 'YYYYMMDD') || '-'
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
            i.vendor_id,
            p.bank_account_id,
            p.amount,
            i.currency,
            p.paid_at,
            i.client_name,
            COALESCE(parent.client_name, leads.customer_name),
            i.document_number,
            i.invoice_number,
            p.bank_name,
            p.method::text,
            p.reference,
            '[]'::jsonb
        FROM invoice_payments p
        JOIN invoices i
            ON i.id = p.invoice_id AND i.tenant_id = p.tenant_id
        LEFT JOIN invoices parent
            ON parent.id = i.parent_invoice_id AND parent.tenant_id = i.tenant_id
        LEFT JOIN leads
            ON leads.id = i.lead_id AND leads.tenant_id = i.tenant_id
        WHERE p.confirmed IS TRUE
          AND p.kind::text = 'payment'
          AND i.invoice_type::text = 'vendors'
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS payment_vouchers_tenant_isolation_policy ON payment_vouchers"
    )
    op.drop_index("ix_payment_vouchers_tenant_vendor", table_name=TABLE)
    op.drop_index("ix_payment_vouchers_tenant_invoice", table_name=TABLE)
    op.drop_index("ix_payment_vouchers_tenant_lead", table_name=TABLE)
    op.drop_index("ix_payment_vouchers_tenant_paid_at", table_name=TABLE)
    op.drop_table(TABLE)

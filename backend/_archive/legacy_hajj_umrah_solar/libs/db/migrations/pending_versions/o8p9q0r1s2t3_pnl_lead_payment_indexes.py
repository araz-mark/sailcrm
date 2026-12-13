"""Add indexes for PNL lead_number receivable/payable lookups.

Revision ID: o8p9q0r1s2t3
Revises: n7o8p9q0r1s2

PNL groups client and vendor invoices by A/C No. (``invoices.account_number``,
the lead number) and sums confirmed receipts vs vendor bills. These composites
speed those joins and date-range scans.

Create Date: 2026-09-17
"""

from alembic import op
import sqlalchemy as sa


revision = "o8p9q0r1s2t3"
down_revision = "n7o8p9q0r1s2"
branch_labels = None
depends_on = None

INVOICES = "invoices"
PAYMENTS = "invoice_payments"


def upgrade() -> None:
    op.create_index(
        "ix_invoices_tenant_type_account_number",
        INVOICES,
        ["tenant_id", "invoice_type", "account_number"],
        postgresql_where=sa.text("account_number IS NOT NULL"),
    )
    op.create_index(
        "ix_invoices_tenant_type_invoice_date",
        INVOICES,
        ["tenant_id", "invoice_type", "invoice_date"],
    )
    op.create_index(
        "ix_invoice_payments_tenant_kind_invoice",
        PAYMENTS,
        ["tenant_id", "kind", "invoice_id", "paid_at"],
        postgresql_where=sa.text("confirmed = true"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_invoice_payments_tenant_kind_invoice",
        table_name=PAYMENTS,
    )
    op.drop_index("ix_invoices_tenant_type_invoice_date", table_name=INVOICES)
    op.drop_index(
        "ix_invoices_tenant_type_account_number",
        table_name=INVOICES,
    )

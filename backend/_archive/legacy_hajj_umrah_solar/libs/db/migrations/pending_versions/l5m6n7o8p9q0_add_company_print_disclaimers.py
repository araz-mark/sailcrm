"""Add tenant print disclaimers to company settings.

Revision ID: l5m6n7o8p9q0
Revises: k4l5m6n7o8p9

tenant_company_settings:
- quotation_invoice_disclaimer (quotations + invoices)
- voucher_disclaimer (vouchers)

Create Date: 2026-09-16
"""

from alembic import op
import sqlalchemy as sa


revision = "l5m6n7o8p9q0"
down_revision = "k4l5m6n7o8p9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenant_company_settings",
        sa.Column("quotation_invoice_disclaimer", sa.Text(), nullable=True),
    )
    op.add_column(
        "tenant_company_settings",
        sa.Column("voucher_disclaimer", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenant_company_settings", "voucher_disclaimer")
    op.drop_column("tenant_company_settings", "quotation_invoice_disclaimer")

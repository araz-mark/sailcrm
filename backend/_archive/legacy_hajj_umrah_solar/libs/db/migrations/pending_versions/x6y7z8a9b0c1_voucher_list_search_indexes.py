"""Add payment_vouchers search indexes for fast voucher picker.

Revision ID: x6y7z8a9b0c1
Revises: w5x6y7z8a9b0

Speeds ILIKE search on voucher number / booking (lead) name / vendor name
and the default tenant-scoped list ordered by created_at / paid_at.

Create Date: 2026-09-22
"""

from alembic import op


revision = "x6y7z8a9b0c1"
down_revision = "w5x6y7z8a9b0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_payment_vouchers_voucher_number_trgm
        ON payment_vouchers
        USING gin (voucher_number gin_trgm_ops)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_payment_vouchers_booking_name_trgm
        ON payment_vouchers
        USING gin (booking_name gin_trgm_ops)
        WHERE booking_name IS NOT NULL
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_payment_vouchers_vendor_name_trgm
        ON payment_vouchers
        USING gin (vendor_name gin_trgm_ops)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_payment_vouchers_tenant_created_at
        ON payment_vouchers (tenant_id, created_at DESC)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_leads_tenant_customer_name_trgm
        ON leads
        USING gin (customer_name gin_trgm_ops)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_leads_tenant_customer_name_trgm")
    op.execute("DROP INDEX IF EXISTS ix_payment_vouchers_tenant_created_at")
    op.execute("DROP INDEX IF EXISTS ix_payment_vouchers_vendor_name_trgm")
    op.execute("DROP INDEX IF EXISTS ix_payment_vouchers_booking_name_trgm")
    op.execute("DROP INDEX IF EXISTS ix_payment_vouchers_voucher_number_trgm")

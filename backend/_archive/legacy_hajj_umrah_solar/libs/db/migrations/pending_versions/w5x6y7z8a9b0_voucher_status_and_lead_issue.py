"""Add voucher status and allow lead-issued vouchers.

Revision ID: w5x6y7z8a9b0
Revises: p9q0r1s2t3u4

Client travel vouchers can be issued when a lead is marked Won (or manually)
before any vendor payout. ``status`` tracks Pending vs Approved; Approved is
the default once all vendor invoices for the lead are paid, but can be set
early by an accountant.

``invoice_id`` / ``payment_id`` / ``paid_at`` become nullable for pre-payment
lead vouchers. Amount may be zero until a payout is attached.

Create Date: 2026-09-22
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "w5x6y7z8a9b0"
down_revision = "p9q0r1s2t3u4"
branch_labels = None
depends_on = None

TABLE = "payment_vouchers"
STATUS_ENUM = "payment_voucher_status"


def upgrade() -> None:
    status_type = postgresql.ENUM(
        "pending",
        "approved",
        name=STATUS_ENUM,
        create_type=False,
    )
    status_type.create(op.get_bind(), checkfirst=True)

    op.add_column(
        TABLE,
        sa.Column(
            "status",
            status_type,
            nullable=False,
            server_default="pending",
        ),
    )

    op.alter_column(TABLE, "invoice_id", existing_type=postgresql.UUID(), nullable=True)
    op.alter_column(TABLE, "payment_id", existing_type=postgresql.UUID(), nullable=True)
    op.alter_column(
        TABLE,
        "paid_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
    )

    op.drop_constraint("ck_payment_vouchers_amount_positive", TABLE, type_="check")
    op.create_check_constraint(
        "ck_payment_vouchers_amount_non_negative",
        TABLE,
        "amount >= 0",
    )

    op.drop_constraint("uq_payment_vouchers_tenant_payment_id", TABLE, type_="unique")
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_payment_vouchers_tenant_payment_id
        ON {TABLE} (tenant_id, payment_id)
        WHERE payment_id IS NOT NULL
        """
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_payment_vouchers_tenant_lead_unpaid
        ON {TABLE} (tenant_id, lead_id)
        WHERE payment_id IS NULL
        """
    )
    op.create_index(
        "ix_payment_vouchers_tenant_status",
        TABLE,
        ["tenant_id", "status"],
    )

    # Existing rows were created after a vendor payout; mark Approved only when
    # every non-cancelled vendor invoice for the lead is completed.
    op.execute(
        f"""
        UPDATE {TABLE} AS v
        SET status = CASE
            WHEN EXISTS (
                SELECT 1
                FROM invoices i
                WHERE i.tenant_id = v.tenant_id
                  AND i.lead_id = v.lead_id
                  AND i.invoice_type::text = 'vendors'
                  AND i.status::text NOT IN ('cancelled', 'completed')
            )
            THEN 'pending'::payment_voucher_status
            ELSE 'approved'::payment_voucher_status
        END
        """
    )


def downgrade() -> None:
    op.drop_index("ix_payment_vouchers_tenant_status", table_name=TABLE)
    op.execute("DROP INDEX IF EXISTS uq_payment_vouchers_tenant_lead_unpaid")
    op.execute("DROP INDEX IF EXISTS uq_payment_vouchers_tenant_payment_id")

    op.execute(
        f"""
        DELETE FROM {TABLE}
        WHERE payment_id IS NULL OR invoice_id IS NULL OR paid_at IS NULL
        """
    )

    op.create_unique_constraint(
        "uq_payment_vouchers_tenant_payment_id",
        TABLE,
        ["tenant_id", "payment_id"],
    )

    op.drop_constraint("ck_payment_vouchers_amount_non_negative", TABLE, type_="check")
    op.create_check_constraint(
        "ck_payment_vouchers_amount_positive",
        TABLE,
        "amount > 0",
    )

    op.alter_column(
        TABLE,
        "paid_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
    )
    op.alter_column(TABLE, "payment_id", existing_type=postgresql.UUID(), nullable=False)
    op.alter_column(TABLE, "invoice_id", existing_type=postgresql.UUID(), nullable=False)

    op.drop_column(TABLE, "status")
    postgresql.ENUM(name=STATUS_ENUM).drop(op.get_bind(), checkfirst=True)

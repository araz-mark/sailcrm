"""Add indexes for vendor/client ledger filters.

Revision ID: n7o8p9q0r1s2
Revises: m6n7o8p9q0r1

Ledger party filters read ``ledger_entries`` (posted from ``invoice_payments``).
``invoice_payments`` already has ``(tenant_id, invoice_id, paid_at)`` and
``(tenant_id, paid_at)``. ``invoices`` already has tenant+vendor, tenant+lead,
and tenant+client_name; this adds type-prefixed composites for vendor/client
invoice scans.

Create Date: 2026-09-17
"""

from alembic import op
import sqlalchemy as sa


revision = "n7o8p9q0r1s2"
down_revision = "m6n7o8p9q0r1"
branch_labels = None
depends_on = None

LEDGER = "ledger_entries"
INVOICES = "invoices"


def upgrade() -> None:
    op.create_index(
        "ix_ledger_entries_tenant_counterparty",
        LEDGER,
        ["tenant_id", "counterparty_type", "counterparty_id", "occurred_at"],
    )
    op.create_index(
        "ix_ledger_entries_tenant_counterparty_name",
        LEDGER,
        ["tenant_id", "counterparty_type", "counterparty_name"],
    )
    op.create_index(
        "ix_invoices_tenant_type_vendor",
        INVOICES,
        ["tenant_id", "invoice_type", "vendor_id"],
        postgresql_where=sa.text("vendor_id IS NOT NULL"),
    )
    op.create_index(
        "ix_invoices_tenant_type_lead",
        INVOICES,
        ["tenant_id", "invoice_type", "lead_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_invoices_tenant_type_lead", table_name=INVOICES)
    op.drop_index("ix_invoices_tenant_type_vendor", table_name=INVOICES)
    op.drop_index("ix_ledger_entries_tenant_counterparty_name", table_name=LEDGER)
    op.drop_index("ix_ledger_entries_tenant_counterparty", table_name=LEDGER)

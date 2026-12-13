"""Add client/vendor invoice type and payment extras.

Revision ID: j3k4l5m6n7o8
Revises: i2j3k4l5m6n7

``invoices.invoice_type`` distinguishes customer AR from vendor AP on the
same table. Payment history gains ``payment`` (money out to a vendor) and
``other`` method, plus a payment-proof document id. One client invoice
per quotation; one vendor invoice per (quotation, vendor).

Create Date: 2026-09-15
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "j3k4l5m6n7o8"
down_revision = "i2j3k4l5m6n7"
branch_labels = None
depends_on = None

INVOICES_TABLE = "invoices"
PAYMENTS_TABLE = "invoice_payments"


def _create_enum(name: str, values: list[str]) -> postgresql.ENUM:
    enum_type = postgresql.ENUM(*values, name=name, create_type=False)
    enum_type.create(op.get_bind(), checkfirst=True)
    return enum_type


def upgrade() -> None:
    op.execute("ALTER TYPE invoice_payment_kind ADD VALUE IF NOT EXISTS 'payment'")
    op.execute("ALTER TYPE invoice_payment_method ADD VALUE IF NOT EXISTS 'other'")
    op.execute("ALTER TYPE clientdocumenttype ADD VALUE IF NOT EXISTS 'payment_proof'")

    invoice_type = _create_enum("invoice_type", ["clients", "vendors"])
    op.add_column(
        INVOICES_TABLE,
        sa.Column(
            "invoice_type",
            invoice_type,
            nullable=False,
            server_default=sa.text("'clients'::invoice_type"),
        ),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("vendor_id", UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("parent_invoice_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_invoices_vendor_id",
        INVOICES_TABLE,
        "vendors",
        ["vendor_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_invoices_parent_invoice_id",
        INVOICES_TABLE,
        INVOICES_TABLE,
        ["parent_invoice_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_constraint("uq_invoices_tenant_quotation_id", INVOICES_TABLE, type_="unique")
    op.create_index(
        "uq_invoices_tenant_client_quotation",
        INVOICES_TABLE,
        ["tenant_id", "quotation_id"],
        unique=True,
        postgresql_where=sa.text("invoice_type = 'clients'"),
    )
    op.create_index(
        "uq_invoices_tenant_vendor_quotation",
        INVOICES_TABLE,
        ["tenant_id", "quotation_id", "vendor_id"],
        unique=True,
        postgresql_where=sa.text("invoice_type = 'vendors' AND vendor_id IS NOT NULL"),
    )
    op.create_index(
        "ix_invoices_tenant_invoice_type",
        INVOICES_TABLE,
        ["tenant_id", "invoice_type"],
    )
    op.create_index(
        "ix_invoices_tenant_vendor_id",
        INVOICES_TABLE,
        ["tenant_id", "vendor_id"],
    )
    op.create_index(
        "ix_invoices_tenant_parent_invoice",
        INVOICES_TABLE,
        ["tenant_id", "parent_invoice_id"],
    )

    op.add_column(
        PAYMENTS_TABLE,
        sa.Column("proof_document_id", UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        PAYMENTS_TABLE,
        sa.Column("vendor_iban", sa.String(length=34), nullable=True),
    )


def downgrade() -> None:
    op.drop_column(PAYMENTS_TABLE, "vendor_iban")
    op.drop_column(PAYMENTS_TABLE, "proof_document_id")

    op.drop_index("ix_invoices_tenant_parent_invoice", table_name=INVOICES_TABLE)
    op.drop_index("ix_invoices_tenant_vendor_id", table_name=INVOICES_TABLE)
    op.drop_index("ix_invoices_tenant_invoice_type", table_name=INVOICES_TABLE)
    op.drop_index("uq_invoices_tenant_vendor_quotation", table_name=INVOICES_TABLE)
    op.drop_index("uq_invoices_tenant_client_quotation", table_name=INVOICES_TABLE)
    op.create_unique_constraint(
        "uq_invoices_tenant_quotation_id",
        INVOICES_TABLE,
        ["tenant_id", "quotation_id"],
    )
    op.drop_constraint("fk_invoices_parent_invoice_id", INVOICES_TABLE, type_="foreignkey")
    op.drop_constraint("fk_invoices_vendor_id", INVOICES_TABLE, type_="foreignkey")
    op.drop_column(INVOICES_TABLE, "parent_invoice_id")
    op.drop_column(INVOICES_TABLE, "vendor_id")
    op.drop_column(INVOICES_TABLE, "invoice_type")
    op.execute("DROP TYPE IF EXISTS invoice_type")

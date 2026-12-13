"""Add the proposal (invoice document) written against a tenant contact.

Revision ID: e4f5a6b7c8d9
Revises: d9e0f1a2b3c4
Create Date: 2026-11-12

A lead already stores the products it was quoted on (``contact_products``) and
the money summary of that quote (``contacts.total_price`` ... ``final_price``).
The proposal is the *document* built from those numbers: the invoice number the
client sees, the invoice and due dates, the payment notes and the footer.

What is deliberately not stored here:

* the product lines - they are read from ``contact_products``, because the lead
  is the quote and a second copy would drift the moment a line is edited;
* every derived amount (subtotal, discount money, GST money, total) - they are
  recomputed from the lines and the two percentages that *are* stored, so the
  printed document can never disagree with its own rows.

``discount_percent`` / ``gst_percent`` start as a copy of the lead's rates and
are then owned by the document: haggling on the invoice must not silently
rewrite the quote the sales team quoted.

One document per lead (``uq_contact_proposals_tenant_contact``) and one number
per tenant (``uq_contact_proposals_tenant_number``); both are what the drawer's
"open the proposal" button relies on instead of scanning for the latest row.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "e4f5a6b7c8d9"
down_revision = "d9e0f1a2b3c4"
branch_labels = None
depends_on = None

_TABLE = "contact_proposals"

# ``INV-202611-0007``: prefix, the month it was raised in, then the month's own
# sequence. 40 leaves room for a longer tenant prefix without a migration.
_NUMBER_MAX_LENGTH = 40
_CURRENCY_MAX_LENGTH = 3

# Percentages need room for 100.00 only; the money a document prints is derived
# on read and deliberately has no column of its own here.
_PERCENT = sa.Numeric(5, 2)


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column(
            "contact_id",
            UUID(as_uuid=True),
            nullable=False,
            comment="Lead the document was raised for.",
        ),
        sa.Column(
            "proposal_number",
            sa.String(length=_NUMBER_MAX_LENGTH),
            nullable=False,
            comment="Number printed on the document; generated per tenant and month.",
        ),
        sa.Column(
            "currency",
            sa.String(length=_CURRENCY_MAX_LENGTH),
            nullable=False,
            server_default=sa.text("'USD'"),
            comment="Tenant currency captured when the document was raised.",
        ),
        sa.Column(
            "invoice_date",
            sa.Date(),
            nullable=False,
            server_default=sa.text("CURRENT_DATE"),
            comment="Date printed as the invoice date; editable on the document.",
        ),
        sa.Column(
            "due_date",
            sa.Date(),
            nullable=True,
            comment="Payment due date; null when the client pays on receipt.",
        ),
        sa.Column(
            "discount_percent",
            _PERCENT,
            nullable=False,
            server_default=sa.text("0"),
            comment="Document discount; starts as a copy of the lead's rate.",
        ),
        sa.Column(
            "gst_percent",
            _PERCENT,
            nullable=False,
            server_default=sa.text("0"),
            comment="GST charged on the discounted subtotal.",
        ),
        sa.Column(
            "notes",
            sa.Text(),
            nullable=True,
            comment="Payment terms or message printed under the totals.",
        ),
        sa.Column(
            "footer",
            sa.Text(),
            nullable=True,
            comment="Closing line printed at the bottom of the document.",
        ),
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
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"],
            ["contacts.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "btrim(proposal_number) <> ''",
            name="ck_contact_proposals_number_not_blank",
        ),
        sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_contact_proposals_currency_format",
        ),
        # A due date before the invoice date would print as already overdue.
        sa.CheckConstraint(
            "due_date IS NULL OR due_date >= invoice_date",
            name="ck_contact_proposals_due_date_not_before_invoice_date",
        ),
        sa.CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_contact_proposals_discount_percent",
        ),
        sa.CheckConstraint(
            "gst_percent >= 0 AND gst_percent <= 100",
            name="ck_contact_proposals_gst_percent",
        ),
    )

    # The drawer and the future share link both resolve a lead's document by
    # contact; the unique index is also the "one document per lead" rule.
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_contact_proposals_tenant_contact
        ON {_TABLE} (tenant_id, contact_id);
        """
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_contact_proposals_tenant_number
        ON {_TABLE} (tenant_id, proposal_number);
        """
    )

    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {_TABLE}_tenant_isolation_policy ON {_TABLE}
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    # Every read goes through a resolved tenant_id, so forcing the policy cannot
    # hide a legitimate row.
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY;")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"DROP POLICY IF EXISTS {_TABLE}_tenant_isolation_policy ON {_TABLE};")
    op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY;")
    op.execute("DROP INDEX IF EXISTS uq_contact_proposals_tenant_number;")
    op.execute("DROP INDEX IF EXISTS uq_contact_proposals_tenant_contact;")
    op.drop_table(_TABLE)

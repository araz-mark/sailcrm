"""Add invoices and invoice_payments tables.

Revision ID: a2c3d4e5f6g7
Revises: z1a2b3c4d5e6

Customer invoices are created from a quotation. Payments are stored as a
history ledger; invoice status is pending / partial / completed.

Create Date: 2026-08-18
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "a2c3d4e5f6g7"
down_revision = "z1a2b3c4d5e6"
branch_labels = None
depends_on = None

INVOICES_TABLE = "invoices"
PAYMENTS_TABLE = "invoice_payments"


def _create_enum(name: str, values: list[str]) -> postgresql.ENUM:
    enum_type = postgresql.ENUM(*values, name=name, create_type=False)
    enum_type.create(op.get_bind(), checkfirst=True)
    return enum_type


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def upgrade() -> None:
    invoice_status = _create_enum(
        "invoice_status",
        ["pending", "partial", "completed", "cancelled"],
    )

    op.create_table(
        INVOICES_TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("quotation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("invoice_number", sa.String(length=32), nullable=False),
        sa.Column("quotation_number", sa.String(length=32), nullable=False),
        sa.Column("client_name", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            invoice_status,
            nullable=False,
            server_default=sa.text("'pending'::invoice_status"),
        ),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column(
            "currency",
            sa.String(length=3),
            nullable=False,
            server_default="PKR",
        ),
        sa.Column(
            "total_amount",
            sa.Numeric(14, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "paid_amount",
            sa.Numeric(14, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "remaining_amount",
            sa.Numeric(14, 2),
            sa.Computed("total_amount - paid_amount", persisted=True),
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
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
            ["lead_id"],
            ["leads.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["quotation_id"],
            ["quotations.id"],
            ondelete="RESTRICT",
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
            "total_amount >= 0",
            name="ck_invoices_total_amount_non_negative",
        ),
        sa.CheckConstraint(
            "paid_amount >= 0",
            name="ck_invoices_paid_amount_non_negative",
        ),
        sa.CheckConstraint(
            "paid_amount <= total_amount",
            name="ck_invoices_paid_not_exceed_total",
        ),
        sa.CheckConstraint(
            "due_date IS NULL OR due_date >= invoice_date",
            name="ck_invoices_due_date_not_before_invoice_date",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "invoice_number",
            name="uq_invoices_tenant_invoice_number",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "quotation_id",
            name="uq_invoices_tenant_quotation_id",
        ),
    )

    op.create_index("ix_invoices_tenant_id", INVOICES_TABLE, ["tenant_id"])
    op.create_index(
        "ix_invoices_tenant_lead_id",
        INVOICES_TABLE,
        ["tenant_id", "lead_id"],
    )
    op.create_index(
        "ix_invoices_tenant_status",
        INVOICES_TABLE,
        ["tenant_id", "status"],
    )
    op.create_index(
        "ix_invoices_tenant_due_date",
        INVOICES_TABLE,
        ["tenant_id", "due_date"],
    )
    op.create_index(
        "ix_invoices_tenant_client_name",
        INVOICES_TABLE,
        ["tenant_id", "client_name"],
    )
    op.create_index(
        "ix_invoices_tenant_quotation_number",
        INVOICES_TABLE,
        ["tenant_id", "quotation_number"],
    )
    op.execute(
        f"""
        CREATE INDEX ix_invoices_tenant_analytics
        ON {INVOICES_TABLE} (tenant_id, status)
        INCLUDE (paid_amount, remaining_amount);
        """
    )
    op.execute(
        f"""
        CREATE INDEX ix_invoices_tenant_due_open
        ON {INVOICES_TABLE} (tenant_id, due_date)
        WHERE status IN ('pending', 'partial') AND due_date IS NOT NULL;
        """
    )

    op.create_index(
        "ix_quotations_tenant_customer_name",
        "quotations",
        ["tenant_id", "customer_name"],
    )

    op.create_table(
        PAYMENTS_TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("invoice_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "amount",
            sa.Numeric(14, 2),
            nullable=False,
        ),
        sa.Column(
            "paid_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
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
            [f"{INVOICES_TABLE}.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "amount > 0",
            name="ck_invoice_payments_amount_positive",
        ),
    )

    op.create_index(
        "ix_invoice_payments_tenant_invoice_paid_at",
        PAYMENTS_TABLE,
        ["tenant_id", "invoice_id", "paid_at"],
    )
    op.create_index(
        "ix_invoice_payments_tenant_paid_at",
        PAYMENTS_TABLE,
        ["tenant_id", "paid_at"],
    )

    _enable_rls(INVOICES_TABLE)
    op.execute(
        f"""
        CREATE POLICY invoices_select_policy ON {INVOICES_TABLE}
        FOR SELECT
        USING (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY invoices_insert_policy ON {INVOICES_TABLE}
        FOR INSERT
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM leads l
                WHERE l.id = lead_id
                  AND l.tenant_id = {INVOICES_TABLE}.tenant_id
            )
            AND EXISTS (
                SELECT 1 FROM quotations q
                WHERE q.id = quotation_id
                  AND q.tenant_id = {INVOICES_TABLE}.tenant_id
                  AND q.lead_id = {INVOICES_TABLE}.lead_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY invoices_update_policy ON {INVOICES_TABLE}
        FOR UPDATE
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM leads l
                WHERE l.id = lead_id
                  AND l.tenant_id = {INVOICES_TABLE}.tenant_id
            )
            AND EXISTS (
                SELECT 1 FROM quotations q
                WHERE q.id = quotation_id
                  AND q.tenant_id = {INVOICES_TABLE}.tenant_id
                  AND q.lead_id = {INVOICES_TABLE}.lead_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY invoices_delete_policy ON {INVOICES_TABLE}
        FOR DELETE
        USING (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )

    _enable_rls(PAYMENTS_TABLE)
    op.execute(
        f"""
        CREATE POLICY invoice_payments_select_policy ON {PAYMENTS_TABLE}
        FOR SELECT
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {INVOICES_TABLE} i
                WHERE i.id = invoice_id
                  AND i.tenant_id = {PAYMENTS_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY invoice_payments_insert_policy ON {PAYMENTS_TABLE}
        FOR INSERT
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {INVOICES_TABLE} i
                WHERE i.id = invoice_id
                  AND i.tenant_id = {PAYMENTS_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY invoice_payments_update_policy ON {PAYMENTS_TABLE}
        FOR UPDATE
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {INVOICES_TABLE} i
                WHERE i.id = invoice_id
                  AND i.tenant_id = {PAYMENTS_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY invoice_payments_delete_policy ON {PAYMENTS_TABLE}
        FOR DELETE
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {INVOICES_TABLE} i
                WHERE i.id = invoice_id
                  AND i.tenant_id = {PAYMENTS_TABLE}.tenant_id
            )
        );
        """
    )


def downgrade() -> None:
    for policy in (
        "invoice_payments_select_policy",
        "invoice_payments_insert_policy",
        "invoice_payments_update_policy",
        "invoice_payments_delete_policy",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {PAYMENTS_TABLE};")
    op.execute(f"ALTER TABLE {PAYMENTS_TABLE} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {PAYMENTS_TABLE} DISABLE ROW LEVEL SECURITY;")

    for policy in (
        "invoices_select_policy",
        "invoices_insert_policy",
        "invoices_update_policy",
        "invoices_delete_policy",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {INVOICES_TABLE};")
    op.execute(f"ALTER TABLE {INVOICES_TABLE} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {INVOICES_TABLE} DISABLE ROW LEVEL SECURITY;")

    op.drop_index(
        "ix_invoice_payments_tenant_paid_at",
        table_name=PAYMENTS_TABLE,
    )
    op.drop_index(
        "ix_invoice_payments_tenant_invoice_paid_at",
        table_name=PAYMENTS_TABLE,
    )
    op.drop_table(PAYMENTS_TABLE)

    op.execute(f"DROP INDEX IF EXISTS ix_invoices_tenant_due_open;")
    op.execute(f"DROP INDEX IF EXISTS ix_invoices_tenant_analytics;")
    op.drop_index("ix_invoices_tenant_quotation_number", table_name=INVOICES_TABLE)
    op.drop_index("ix_invoices_tenant_client_name", table_name=INVOICES_TABLE)
    op.drop_index("ix_invoices_tenant_due_date", table_name=INVOICES_TABLE)
    op.drop_index("ix_invoices_tenant_status", table_name=INVOICES_TABLE)
    op.drop_index("ix_invoices_tenant_lead_id", table_name=INVOICES_TABLE)
    op.drop_index("ix_invoices_tenant_id", table_name=INVOICES_TABLE)
    op.drop_table(INVOICES_TABLE)

    op.drop_index("ix_quotations_tenant_customer_name", table_name="quotations")

    op.execute("DROP TYPE IF EXISTS invoice_status")

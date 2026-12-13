"""Extend invoices and payments to match the Create/Edit invoice UI.

Revision ID: f9a0b1c2d3e4
Revises: e8f9a0b1c2d3

Adds invoice header fields (document number, term days, salesperson,
commission, lead type), invoice_lines, and payment-history columns
(kind, method, bank, confirmed).

Create Date: 2026-09-10
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "f9a0b1c2d3e4"
down_revision = "e8f9a0b1c2d3"
branch_labels = None
depends_on = None

INVOICES_TABLE = "invoices"
PAYMENTS_TABLE = "invoice_payments"
LINES_TABLE = "invoice_lines"


def _create_enum(name: str, values: list[str]) -> postgresql.ENUM:
    enum_type = postgresql.ENUM(*values, name=name, create_type=False)
    enum_type.create(op.get_bind(), checkfirst=True)
    return enum_type


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def upgrade() -> None:
    operational_status = _create_enum(
        "invoice_operational_status",
        ["in_process", "completed", "cancelled", "refunded"],
    )
    payment_kind = _create_enum("invoice_payment_kind", ["received", "refund"])
    payment_method = _create_enum(
        "invoice_payment_method",
        ["cheque", "cash", "online", "dd"],
    )

    op.add_column(
        INVOICES_TABLE,
        sa.Column("document_number", sa.String(length=32), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column(
            "term_days",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(INVOICES_TABLE, sa.Column("subject", sa.Text(), nullable=True))
    op.add_column(
        INVOICES_TABLE,
        sa.Column("salesperson", sa.String(length=128), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("consultant", sa.String(length=128), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column(
            "commission_rate",
            sa.Numeric(6, 2),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column(
            "commission_amount",
            sa.Numeric(14, 2),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("lead_type", sa.String(length=32), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("account_number", sa.String(length=64), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column(
            "operational_status",
            operational_status,
            nullable=False,
            server_default=sa.text("'in_process'::invoice_operational_status"),
        ),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("refund_amount", sa.Numeric(14, 2), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("refund_kind", sa.String(length=16), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("refund_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("cost_amount", sa.Numeric(14, 2), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("profit_amount", sa.Numeric(14, 2), nullable=True),
    )
    op.add_column(
        INVOICES_TABLE,
        sa.Column("default_bank_account_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_invoices_default_bank_account_id",
        INVOICES_TABLE,
        "tenant_bank_accounts",
        ["default_bank_account_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_invoices_term_days_non_negative",
        INVOICES_TABLE,
        "term_days >= 0",
    )
    op.create_check_constraint(
        "ck_invoices_commission_rate_non_negative",
        INVOICES_TABLE,
        "commission_rate >= 0",
    )
    op.create_check_constraint(
        "ck_invoices_commission_amount_non_negative",
        INVOICES_TABLE,
        "commission_amount >= 0",
    )

    op.execute(
        sa.text(
            """
            UPDATE invoices i
            SET lead_type = l.lead_type::text,
                account_number = l.lead_number,
                term_days = GREATEST(
                    0,
                    (COALESCE(i.due_date, i.invoice_date) - i.invoice_date)
                ),
                operational_status = CASE i.status
                    WHEN 'completed' THEN 'completed'::invoice_operational_status
                    WHEN 'cancelled' THEN 'cancelled'::invoice_operational_status
                    ELSE 'in_process'::invoice_operational_status
                END
            FROM leads l
            WHERE l.id = i.lead_id
              AND l.tenant_id = i.tenant_id
            """
        )
    )
    op.execute(
        sa.text(
            """
            WITH numbered AS (
              SELECT
                i.id,
                UPPER(LEFT(regexp_replace(i.tenant_id, '[^A-Za-z0-9]', '', 'g'), 3))
                || '-' ||
                CASE COALESCE(i.lead_type, 'custom_umrah')
                  WHEN 'custom_umrah' THEN 'UMC'
                  WHEN 'umrah_package' THEN 'UMP'
                  WHEN 'hajj' THEN 'HAJ'
                  WHEN 'flight' THEN 'FLI'
                  WHEN 'visas' THEN 'VIS'
                  WHEN 'transportation' THEN 'TRS'
                  WHEN 'ziyarat' THEN 'ZIY'
                  ELSE 'INV'
                END
                || '-' ||
                LPAD((
                  ROW_NUMBER() OVER (
                    PARTITION BY i.tenant_id,
                      CASE COALESCE(i.lead_type, 'custom_umrah')
                        WHEN 'custom_umrah' THEN 'UMC'
                        WHEN 'umrah_package' THEN 'UMP'
                        WHEN 'hajj' THEN 'HAJ'
                        WHEN 'flight' THEN 'FLI'
                        WHEN 'visas' THEN 'VIS'
                        WHEN 'transportation' THEN 'TRS'
                        WHEN 'ziyarat' THEN 'ZIY'
                        ELSE 'INV'
                      END
                    ORDER BY i.created_at, i.id
                  )
                )::text, 3, '0') AS doc
              FROM invoices i
              WHERE i.document_number IS NULL
            )
            UPDATE invoices
            SET document_number = numbered.doc
            FROM numbered
            WHERE invoices.id = numbered.id
            """
        )
    )
    op.alter_column(INVOICES_TABLE, "document_number", nullable=False)
    op.create_unique_constraint(
        "uq_invoices_tenant_document_number",
        INVOICES_TABLE,
        ["tenant_id", "document_number"],
    )
    op.create_index(
        "ix_invoices_tenant_document_number",
        INVOICES_TABLE,
        ["tenant_id", "document_number"],
    )
    op.create_index(
        "ix_invoices_tenant_operational_status",
        INVOICES_TABLE,
        ["tenant_id", "operational_status"],
    )
    op.create_index(
        "ix_invoices_tenant_account_number",
        INVOICES_TABLE,
        ["tenant_id", "account_number"],
    )

    op.add_column(
        PAYMENTS_TABLE,
        sa.Column(
            "kind",
            payment_kind,
            nullable=False,
            server_default=sa.text("'received'::invoice_payment_kind"),
        ),
    )
    op.add_column(
        PAYMENTS_TABLE,
        sa.Column(
            "method",
            payment_method,
            nullable=True,
            server_default=sa.text("'online'::invoice_payment_method"),
        ),
    )
    op.add_column(
        PAYMENTS_TABLE,
        sa.Column("bank_account_id", UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        PAYMENTS_TABLE,
        sa.Column("bank_name", sa.String(length=128), nullable=True),
    )
    op.add_column(
        PAYMENTS_TABLE,
        sa.Column(
            "confirmed",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
    )
    op.add_column(
        PAYMENTS_TABLE,
        sa.Column("reference", sa.String(length=64), nullable=True),
    )
    op.create_foreign_key(
        "fk_invoice_payments_bank_account_id",
        PAYMENTS_TABLE,
        "tenant_bank_accounts",
        ["bank_account_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        LINES_TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("invoice_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "position",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column("product", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "unit",
            sa.String(length=16),
            nullable=False,
            server_default="PAX",
        ),
        sa.Column(
            "quantity",
            sa.Numeric(12, 2),
            nullable=False,
            server_default="1",
        ),
        sa.Column(
            "rate",
            sa.Numeric(14, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "discount_percent",
            sa.Numeric(6, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "gst_rate",
            sa.String(length=16),
            nullable=False,
            server_default="none",
        ),
        sa.Column(
            "gst_wht_percent",
            sa.Numeric(6, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column("project", sa.String(length=128), nullable=True),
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
            [f"{INVOICES_TABLE}.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "position >= 1",
            name="ck_invoice_lines_position_positive",
        ),
        sa.CheckConstraint(
            "quantity >= 0",
            name="ck_invoice_lines_quantity_non_negative",
        ),
        sa.CheckConstraint(
            "rate >= 0",
            name="ck_invoice_lines_rate_non_negative",
        ),
        sa.CheckConstraint(
            "discount_percent >= 0",
            name="ck_invoice_lines_discount_percent_non_negative",
        ),
        sa.CheckConstraint(
            "gst_wht_percent >= 0",
            name="ck_invoice_lines_gst_wht_percent_non_negative",
        ),
        sa.CheckConstraint(
            "unit IN ('PAX', 'NIGHT', 'TRIP', 'VISA', 'UNIT')",
            name="ck_invoice_lines_unit_allowed",
        ),
    )
    op.create_index(
        "ix_invoice_lines_tenant_invoice_position",
        LINES_TABLE,
        ["tenant_id", "invoice_id", "position"],
    )

    _enable_rls(LINES_TABLE)
    op.execute(
        f"""
        CREATE POLICY invoice_lines_select_policy ON {LINES_TABLE}
        FOR SELECT
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {INVOICES_TABLE} i
                WHERE i.id = invoice_id
                  AND i.tenant_id = {LINES_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY invoice_lines_insert_policy ON {LINES_TABLE}
        FOR INSERT
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {INVOICES_TABLE} i
                WHERE i.id = invoice_id
                  AND i.tenant_id = {LINES_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY invoice_lines_update_policy ON {LINES_TABLE}
        FOR UPDATE
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {INVOICES_TABLE} i
                WHERE i.id = invoice_id
                  AND i.tenant_id = {LINES_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY invoice_lines_delete_policy ON {LINES_TABLE}
        FOR DELETE
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {INVOICES_TABLE} i
                WHERE i.id = invoice_id
                  AND i.tenant_id = {LINES_TABLE}.tenant_id
            )
        );
        """
    )


def downgrade() -> None:
    for policy in (
        "invoice_lines_select_policy",
        "invoice_lines_insert_policy",
        "invoice_lines_update_policy",
        "invoice_lines_delete_policy",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {LINES_TABLE};")
    op.execute(f"ALTER TABLE {LINES_TABLE} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {LINES_TABLE} DISABLE ROW LEVEL SECURITY;")
    op.drop_index("ix_invoice_lines_tenant_invoice_position", table_name=LINES_TABLE)
    op.drop_table(LINES_TABLE)

    op.drop_constraint(
        "fk_invoice_payments_bank_account_id",
        PAYMENTS_TABLE,
        type_="foreignkey",
    )
    op.drop_column(PAYMENTS_TABLE, "reference")
    op.drop_column(PAYMENTS_TABLE, "confirmed")
    op.drop_column(PAYMENTS_TABLE, "bank_name")
    op.drop_column(PAYMENTS_TABLE, "bank_account_id")
    op.drop_column(PAYMENTS_TABLE, "method")
    op.drop_column(PAYMENTS_TABLE, "kind")

    op.drop_index("ix_invoices_tenant_account_number", table_name=INVOICES_TABLE)
    op.drop_index("ix_invoices_tenant_operational_status", table_name=INVOICES_TABLE)
    op.drop_index("ix_invoices_tenant_document_number", table_name=INVOICES_TABLE)
    op.drop_constraint(
        "uq_invoices_tenant_document_number",
        INVOICES_TABLE,
        type_="unique",
    )
    op.drop_constraint(
        "ck_invoices_commission_amount_non_negative",
        INVOICES_TABLE,
        type_="check",
    )
    op.drop_constraint(
        "ck_invoices_commission_rate_non_negative",
        INVOICES_TABLE,
        type_="check",
    )
    op.drop_constraint(
        "ck_invoices_term_days_non_negative",
        INVOICES_TABLE,
        type_="check",
    )
    op.drop_constraint(
        "fk_invoices_default_bank_account_id",
        INVOICES_TABLE,
        type_="foreignkey",
    )
    op.drop_column(INVOICES_TABLE, "default_bank_account_id")
    op.drop_column(INVOICES_TABLE, "profit_amount")
    op.drop_column(INVOICES_TABLE, "cost_amount")
    op.drop_column(INVOICES_TABLE, "refund_reason")
    op.drop_column(INVOICES_TABLE, "refund_kind")
    op.drop_column(INVOICES_TABLE, "refund_amount")
    op.drop_column(INVOICES_TABLE, "operational_status")
    op.drop_column(INVOICES_TABLE, "account_number")
    op.drop_column(INVOICES_TABLE, "lead_type")
    op.drop_column(INVOICES_TABLE, "commission_amount")
    op.drop_column(INVOICES_TABLE, "commission_rate")
    op.drop_column(INVOICES_TABLE, "consultant")
    op.drop_column(INVOICES_TABLE, "salesperson")
    op.drop_column(INVOICES_TABLE, "subject")
    op.drop_column(INVOICES_TABLE, "term_days")
    op.drop_column(INVOICES_TABLE, "document_number")

    op.execute("DROP TYPE IF EXISTS invoice_payment_method")
    op.execute("DROP TYPE IF EXISTS invoice_payment_kind")
    op.execute("DROP TYPE IF EXISTS invoice_operational_status")

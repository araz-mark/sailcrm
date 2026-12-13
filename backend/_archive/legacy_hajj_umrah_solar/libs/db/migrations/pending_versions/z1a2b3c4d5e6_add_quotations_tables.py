"""Add quotations and quotation_line_items tables.

Revision ID: z1a2b3c4d5e6
Revises: y9z0a1b2c3d4

Customer-facing commercial documents snapshotted from a package option.
Tenant branding (name, email, address, phone, logo) is not stored here —
it is loaded from ``tenant_company_settings`` via ``company_settings_id``.

Create Date: 2026-08-18
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "z1a2b3c4d5e6"
down_revision = "y9z0a1b2c3d4"
branch_labels = None
depends_on = None

QUOTATIONS_TABLE = "quotations"
LINE_ITEMS_TABLE = "quotation_line_items"


def _create_enum(name: str, values: list[str]) -> postgresql.ENUM:
    enum_type = postgresql.ENUM(*values, name=name, create_type=False)
    enum_type.create(op.get_bind(), checkfirst=True)
    return enum_type


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def upgrade() -> None:
    quotation_status = _create_enum(
        "quotation_status",
        [
            "draft",
            "issued",
            "shared",
            "accepted",
            "expired",
            "cancelled",
            "superseded",
        ],
    )
    line_type = _create_enum(
        "quotation_line_type",
        ["hotel", "visa", "flight", "transport", "ziyarat"],
    )
    line_subtype = _create_enum(
        "quotation_line_subtype",
        [
            "makkah_hotel",
            "madinah_hotel",
            "umrah_visa",
            "flight",
            "transport",
            "makkah_ziyarat",
            "madinah_ziyarat",
        ],
    )

    op.create_table(
        QUOTATIONS_TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", UUID(as_uuid=True), nullable=True),
        sa.Column("package_option_id", UUID(as_uuid=True), nullable=True),
        sa.Column("package_version_id", UUID(as_uuid=True), nullable=True),
        sa.Column("company_settings_id", UUID(as_uuid=True), nullable=True),
        sa.Column("quotation_number", sa.String(length=32), nullable=False),
        sa.Column(
            "status",
            quotation_status,
            nullable=False,
            server_default=sa.text("'draft'::quotation_status"),
        ),
        sa.Column("quotation_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column(
            "currency",
            sa.String(length=3),
            nullable=False,
            server_default="SAR",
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
        sa.Column("package_name", sa.String(length=150), nullable=True),
        sa.Column("customer_name", sa.String(length=255), nullable=False),
        sa.Column("customer_phone", sa.String(length=50), nullable=True),
        sa.Column("customer_email", sa.String(length=255), nullable=True),
        sa.Column("pdf_document_id", UUID(as_uuid=True), nullable=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("shared_at", sa.DateTime(timezone=True), nullable=True),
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
            ["workspace_id"],
            ["package_workspaces.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["package_option_id"],
            ["package_options.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["package_version_id"],
            ["package_versions.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["company_settings_id"],
            ["tenant_company_settings.id"],
            ondelete="SET NULL",
            name="fk_quotations_company_settings_id",
        ),
        sa.ForeignKeyConstraint(
            ["pdf_document_id"],
            ["client_documents.id"],
            ondelete="SET NULL",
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
            name="ck_quotations_total_amount_non_negative",
        ),
        sa.CheckConstraint(
            "paid_amount >= 0",
            name="ck_quotations_paid_amount_non_negative",
        ),
        sa.CheckConstraint(
            "paid_amount <= total_amount",
            name="ck_quotations_paid_not_exceed_total",
        ),
        sa.CheckConstraint(
            "due_date IS NULL OR due_date >= quotation_date",
            name="ck_quotations_due_date_not_before_quotation_date",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "quotation_number",
            name="uq_quotations_tenant_quotation_number",
        ),
    )

    op.create_index(
        "ix_quotations_tenant_lead_created_at",
        QUOTATIONS_TABLE,
        ["tenant_id", "lead_id", "created_at"],
    )
    op.create_index(
        "ix_quotations_tenant_lead_id",
        QUOTATIONS_TABLE,
        ["tenant_id", "lead_id", "id"],
    )
    op.create_index(
        "ix_quotations_tenant_status",
        QUOTATIONS_TABLE,
        ["tenant_id", "status"],
    )
    op.create_index(
        "ix_quotations_tenant_company_settings",
        QUOTATIONS_TABLE,
        ["tenant_id", "company_settings_id"],
    )
    op.create_index(
        "ix_quotations_tenant_package_option",
        QUOTATIONS_TABLE,
        ["tenant_id", "package_option_id"],
    )

    op.create_table(
        LINE_ITEMS_TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("quotation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("line_type", line_type, nullable=False),
        sa.Column("line_subtype", line_subtype, nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "quantity",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column(
            "unit_price",
            sa.Numeric(14, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "line_total",
            sa.Numeric(14, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "sort_order",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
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
            ["quotation_id"],
            [f"{QUOTATIONS_TABLE}.id"],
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
            "quantity >= 1",
            name="ck_quotation_line_items_quantity_positive",
        ),
        sa.CheckConstraint(
            "unit_price >= 0",
            name="ck_quotation_line_items_unit_price_non_negative",
        ),
        sa.CheckConstraint(
            "line_total >= 0",
            name="ck_quotation_line_items_line_total_non_negative",
        ),
    )

    op.create_index(
        "ix_quotation_line_items_tenant_quotation_sort",
        LINE_ITEMS_TABLE,
        ["tenant_id", "quotation_id", "sort_order"],
    )
    op.create_index(
        "ix_quotation_line_items_tenant_id",
        LINE_ITEMS_TABLE,
        ["tenant_id"],
    )

    _enable_rls(QUOTATIONS_TABLE)
    op.execute(
        f"""
        CREATE POLICY quotations_select_policy ON {QUOTATIONS_TABLE}
        FOR SELECT
        USING (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY quotations_insert_policy ON {QUOTATIONS_TABLE}
        FOR INSERT
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM leads l
                WHERE l.id = lead_id
                  AND l.tenant_id = {QUOTATIONS_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY quotations_update_policy ON {QUOTATIONS_TABLE}
        FOR UPDATE
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM leads l
                WHERE l.id = lead_id
                  AND l.tenant_id = {QUOTATIONS_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY quotations_delete_policy ON {QUOTATIONS_TABLE}
        FOR DELETE
        USING (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )

    _enable_rls(LINE_ITEMS_TABLE)
    op.execute(
        f"""
        CREATE POLICY quotation_line_items_select_policy ON {LINE_ITEMS_TABLE}
        FOR SELECT
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {QUOTATIONS_TABLE} q
                WHERE q.id = quotation_id
                  AND q.tenant_id = {LINE_ITEMS_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY quotation_line_items_insert_policy ON {LINE_ITEMS_TABLE}
        FOR INSERT
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {QUOTATIONS_TABLE} q
                WHERE q.id = quotation_id
                  AND q.tenant_id = {LINE_ITEMS_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY quotation_line_items_update_policy ON {LINE_ITEMS_TABLE}
        FOR UPDATE
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {QUOTATIONS_TABLE} q
                WHERE q.id = quotation_id
                  AND q.tenant_id = {LINE_ITEMS_TABLE}.tenant_id
            )
        );
        """
    )
    op.execute(
        f"""
        CREATE POLICY quotation_line_items_delete_policy ON {LINE_ITEMS_TABLE}
        FOR DELETE
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
            AND EXISTS (
                SELECT 1 FROM {QUOTATIONS_TABLE} q
                WHERE q.id = quotation_id
                  AND q.tenant_id = {LINE_ITEMS_TABLE}.tenant_id
            )
        );
        """
    )


def downgrade() -> None:
    for policy in (
        "quotation_line_items_select_policy",
        "quotation_line_items_insert_policy",
        "quotation_line_items_update_policy",
        "quotation_line_items_delete_policy",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {LINE_ITEMS_TABLE};")
    op.execute(f"ALTER TABLE {LINE_ITEMS_TABLE} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {LINE_ITEMS_TABLE} DISABLE ROW LEVEL SECURITY;")

    for policy in (
        "quotations_select_policy",
        "quotations_insert_policy",
        "quotations_update_policy",
        "quotations_delete_policy",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {QUOTATIONS_TABLE};")
    op.execute(f"ALTER TABLE {QUOTATIONS_TABLE} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {QUOTATIONS_TABLE} DISABLE ROW LEVEL SECURITY;")

    op.drop_index(
        "ix_quotation_line_items_tenant_quotation_sort",
        table_name=LINE_ITEMS_TABLE,
    )
    op.drop_index("ix_quotation_line_items_tenant_id", table_name=LINE_ITEMS_TABLE)
    op.drop_table(LINE_ITEMS_TABLE)

    op.drop_index(
        "ix_quotations_tenant_package_option",
        table_name=QUOTATIONS_TABLE,
    )
    op.drop_index(
        "ix_quotations_tenant_company_settings",
        table_name=QUOTATIONS_TABLE,
    )
    op.drop_index("ix_quotations_tenant_status", table_name=QUOTATIONS_TABLE)
    op.drop_index("ix_quotations_tenant_lead_id", table_name=QUOTATIONS_TABLE)
    op.drop_index(
        "ix_quotations_tenant_lead_created_at",
        table_name=QUOTATIONS_TABLE,
    )
    op.drop_table(QUOTATIONS_TABLE)

    op.execute("DROP TYPE IF EXISTS quotation_line_subtype")
    op.execute("DROP TYPE IF EXISTS quotation_line_type")
    op.execute("DROP TYPE IF EXISTS quotation_status")

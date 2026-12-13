"""Add vendors master table.

Revision ID: h9i0j1k2l3m4
Revises: g8h9i0j1k2l3
Create Date: 2026-09-01

Tenant-scoped supplier catalog. One vendor may provide multiple services
(hotel, visa, transportation, ziyarat, flight, other) stored as a
PostgreSQL enum array on ``service_types``.

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "h9i0j1k2l3m4"
down_revision = "g8h9i0j1k2l3"
branch_labels = None
depends_on = None

VENDORS_TABLE = "vendors"

VENDOR_ENUMS = ("vendor_service_type",)

VENDOR_SERVICE_TYPES = (
    "hotel",
    "visa",
    "transportation",
    "ziyarat",
    "flight",
    "other",
)


def _create_enum(name: str, values: list[str]) -> postgresql.ENUM:
    enum_type = postgresql.ENUM(*values, name=name, create_type=False)
    enum_type.create(op.get_bind(), checkfirst=True)
    return enum_type


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def upgrade() -> None:
    vendor_service_type = _create_enum("vendor_service_type", list(VENDOR_SERVICE_TYPES))

    op.create_table(
        VENDORS_TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("vendor_name", sa.String(length=128), nullable=False),
        sa.Column(
            "service_types",
            postgresql.ARRAY(vendor_service_type),
            nullable=False,
        ),
        sa.Column("contact_name", sa.String(length=128), nullable=True),
        sa.Column("phone", sa.String(length=50), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("whatsapp", sa.String(length=50), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column(
            "currency",
            sa.String(length=3),
            nullable=False,
            server_default="SAR",
        ),
        sa.Column("payment_terms_days", sa.Integer(), nullable=True),
        sa.Column("bank_name", sa.String(length=128), nullable=True),
        sa.Column("account_title", sa.String(length=128), nullable=True),
        sa.Column("iban", sa.String(length=34), nullable=True),
        sa.Column(
            "active",
            sa.Boolean(),
            nullable=False,
            server_default="true",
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
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint(
            "tenant_id",
            "vendor_name",
            name="uq_vendors_tenant_name",
        ),
        sa.CheckConstraint(
            "cardinality(service_types) >= 1",
            name="ck_vendors_service_types_not_empty",
        ),
        sa.CheckConstraint(
            "payment_terms_days IS NULL OR payment_terms_days >= 0",
            name="ck_vendors_payment_terms_days_non_negative",
        ),
    )

    # Tenant list / name picker: WHERE tenant_id AND active ORDER BY vendor_name.
    # INCLUDE (id) covers SELECT id, vendor_name for package components and invoices.
    op.execute(
        f"""
        CREATE INDEX ix_vendors_tenant_active_name
        ON {VENDORS_TABLE} (tenant_id, active, vendor_name)
        INCLUDE (id);
        """
    )
    # Array containment: service_types @> ARRAY['hotel']::vendor_service_type[]
    # Bitmap-combined with the tenant btree index for package-component pickers.
    op.create_index(
        "ix_vendors_service_types",
        VENDORS_TABLE,
        ["service_types"],
        postgresql_using="gin",
    )
    # Hot path: active vendors only (package components + won-lead invoices).
    op.create_index(
        "ix_vendors_service_types_active",
        VENDORS_TABLE,
        ["service_types"],
        postgresql_using="gin",
        postgresql_where=sa.text("active = true"),
    )

    _enable_rls(VENDORS_TABLE)
    op.execute(
        f"""
        CREATE POLICY vendors_select_policy ON {VENDORS_TABLE}
        FOR SELECT
        USING (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY vendors_insert_policy ON {VENDORS_TABLE}
        FOR INSERT
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY vendors_update_policy ON {VENDORS_TABLE}
        FOR UPDATE
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(
        f"""
        CREATE POLICY vendors_delete_policy ON {VENDORS_TABLE}
        FOR DELETE
        USING (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )


def downgrade() -> None:
    for policy in (
        "vendors_select_policy",
        "vendors_insert_policy",
        "vendors_update_policy",
        "vendors_delete_policy",
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {VENDORS_TABLE};")
    op.execute(f"ALTER TABLE {VENDORS_TABLE} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {VENDORS_TABLE} DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_vendors_service_types_active", table_name=VENDORS_TABLE)
    op.drop_index("ix_vendors_service_types", table_name=VENDORS_TABLE)
    op.execute("DROP INDEX IF EXISTS ix_vendors_tenant_active_name;")
    op.drop_table(VENDORS_TABLE)

    for enum_name in VENDOR_ENUMS:
        op.execute(sa.text(f"DROP TYPE IF EXISTS {enum_name}"))

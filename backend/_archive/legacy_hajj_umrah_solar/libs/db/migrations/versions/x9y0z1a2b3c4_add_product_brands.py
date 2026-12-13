"""Add the tenant-scoped manufacturer/brand list.

Revision ID: x9y0z1a2b3c4
Revises: w8x9y0z1a2b3
Create Date: 2026-11-07

The catalogue forms used to offer a hardcoded list of manufacturers per tab,
which cannot hold for more than one tenant: every tenant buys from (and sells
under) its own brands. ``product_brands`` keeps that vocabulary per tenant and
per catalogue tab, and the product forms read it instead of the build-time
list.

``products.brand`` stays a free-text column: it is a historical record of what
was sold, so deleting or renaming a brand here must not rewrite sold products.
The table is therefore a picker source, not a foreign key.

Every tenant that already exists is backfilled with the starter list the
frontend used to hardcode (``seed_default_product_brands``). The same function
is called when a tenant is created, so a new tenant's forms are never empty.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "x9y0z1a2b3c4"
down_revision = "w8x9y0z1a2b3"
branch_labels = None
depends_on = None

PRODUCT_CATEGORIES = "'panels', 'inverters', 'batteries', 'services', 'packages'"

# The starter vocabulary: exactly the arrays the five forms shipped with
# (frontend catalog.ts), so switching the pickers to the database changes no
# tenant's options on day one. Everything here is editable per tenant.
DEFAULT_BRANDS: tuple[tuple[str, str], ...] = (
    ("panels", "Jinko Solar"),
    ("panels", "Longi"),
    ("panels", "Trina Solar"),
    ("panels", "Canadian Solar"),
    ("panels", "JA Solar"),
    ("inverters", "Huawei"),
    ("inverters", "Growatt"),
    ("inverters", "Solis"),
    ("inverters", "Sungrow"),
    ("inverters", "GoodWe"),
    ("batteries", "Pylontech"),
    ("batteries", "Narada"),
    ("batteries", "OSW"),
    ("batteries", "Phoenix"),
    ("batteries", "Ampinvt"),
    ("services", "AeroSolar crew"),
    ("services", "Certified partner"),
    ("packages", "AeroSolar"),
    ("packages", "SunVolt"),
    ("packages", "GreenGrid"),
)


def _seed_function_sql() -> str:
    """``INSERT`` the starter list for one tenant, skipping names it already has."""
    values = ",\n            ".join(
        f"($1, '{category}', '{name}')" for category, name in DEFAULT_BRANDS
    )
    return f"""
        INSERT INTO product_brands (tenant_id, category, name)
        VALUES
            {values}
        ON CONFLICT (tenant_id, category, lower(name)) DO NOTHING
    """


def upgrade() -> None:
    op.create_table(
        "product_brands",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
            comment="Hidden brands stay for old products but leave the pickers.",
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
        sa.CheckConstraint(
            f"category IN ({PRODUCT_CATEGORIES})",
            name="ck_product_brands_category",
        ),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_product_brands_name_not_blank"),
    )

    # One brand name per tab per tenant, case-insensitively. The same index
    # serves the form lookup (leading tenant_id + category) in name order.
    op.execute(
        """
        CREATE UNIQUE INDEX uq_product_brands_tenant_category_name
        ON product_brands (tenant_id, category, lower(name));
        """
    )
    op.create_index(
        "ix_product_brands_tenant_category_active",
        "product_brands",
        ["tenant_id", "category", "is_active"],
    )

    # New tenants call this from the signup transaction; existing tenants are
    # backfilled below so no tenant lands on an empty picker.
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION seed_default_product_brands(p_tenant_id text)
        RETURNS void
        LANGUAGE sql
        AS $function$
        {_seed_function_sql()}
        $function$;
        """
    )
    op.execute("SELECT seed_default_product_brands(tenant_id) FROM tenants;")

    op.execute("ALTER TABLE product_brands ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY product_brands_tenant_isolation_policy ON product_brands
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    # Every reader resolves tenant_id before touching this table, so forcing
    # the policy cannot hide a legitimate row.
    op.execute("ALTER TABLE product_brands FORCE ROW LEVEL SECURITY;")


def downgrade() -> None:
    op.execute("ALTER TABLE product_brands NO FORCE ROW LEVEL SECURITY;")
    op.execute(
        "DROP POLICY IF EXISTS product_brands_tenant_isolation_policy ON product_brands;"
    )
    op.execute("ALTER TABLE product_brands DISABLE ROW LEVEL SECURITY;")
    op.execute("DROP FUNCTION IF EXISTS seed_default_product_brands(text);")
    op.drop_index("ix_product_brands_tenant_category_active", "product_brands")
    op.execute("DROP INDEX IF EXISTS uq_product_brands_tenant_category_name;")
    op.drop_table("product_brands")

"""Add the tenant ecommerce (shop-storefront) catalogue.

Revision ID: a1b2c3d4e5f7
Revises: c2d3e4f5a6b7
Create Date: 2026-11-14

Shop products are not a sixth ``products`` tab: a shop product has no single
SKU, price or stock number, it has a variant matrix. The schema follows
Shopify's shape:

* ``ecommerce_products`` is the listing (title, handle, vendor, type,
  collection, tags, publishing status). ``product_type`` is deliberately free
  text with no CHECK list — a tenant sells whatever it sells.
* ``ecommerce_product_options`` / ``ecommerce_product_option_values`` are the
  axes ("Size", "Colour") and their values. Positions order them, and the UI
  caps a product at three axes.
* ``ecommerce_product_variants`` holds the sellable rows: sku, barcode,
  ``unit_price`` (Shopify "Price"), ``compare_at_price`` (the struck-through
  offer) and ``buy_price`` (Shopify "Cost per item"), plus weight and the
  out-of-stock policy.
* ``ecommerce_variant_option_values`` maps a variant back to one value per
  axis, which is what lets the storefront print "S / Black".
* ``ecommerce_product_media`` is the gallery; position 0 is the cover.

Stock follows Shopify too: the quantity does not live on the variant. It is
the sum of ``ecommerce_inventory_levels.available`` across the tenant's
locations, and every change is appended to ``ecommerce_inventory_movements``
so the running total always has an audit trail.

SKUs are unique per tenant (case-insensitively) and handles are unique per
tenant among live products. A variant's prices are constrained here as well:
``compare_at_price`` must actually be higher than ``unit_price``.

Every table carries ``tenant_id`` so its row-level security policy evaluates
without joining a parent, and every reader resolves the tenant first, so the
policies are forced like the rest of the catalogue.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, UUID


revision = "a1b2c3d4e5f7"
down_revision = "c2d3e4f5a6b7"
branch_labels = None
depends_on = None


CHANNELS = "'shopify', 'woocommerce', 'custom'"
STATUSES = "'active', 'draft', 'archived'"
WEIGHT_UNITS = "'kg', 'g', 'lb', 'oz'"
INVENTORY_POLICIES = "'deny', 'continue'"
MOVEMENT_REASONS = "'manual', 'order', 'return', 'restock', 'correction'"

DEFAULT_LOCATION_NAME = "Main location"

# Tables that get the tenant isolation policy, in creation order.
TENANT_TABLES = (
    "ecommerce_products",
    "ecommerce_product_options",
    "ecommerce_product_option_values",
    "ecommerce_product_variants",
    "ecommerce_variant_option_values",
    "ecommerce_product_media",
    "ecommerce_locations",
    "ecommerce_inventory_levels",
    "ecommerce_inventory_movements",
)


def _uuid_pk() -> sa.Column:
    return sa.Column(
        "id",
        UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )


def _tenant_id_column() -> sa.Column:
    return sa.Column("tenant_id", sa.String(length=50), nullable=False)


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )


def _updated_at() -> sa.Column:
    return sa.Column(
        "updated_at",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )


def _audit_columns() -> list[sa.Column]:
    """Who wrote the row; mirrors the catalogue's product table."""
    return [
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
    ]


def _tenant_foreign_key(table: str) -> sa.ForeignKeyConstraint:
    """Cascade a tenant delete into its shop rows."""
    return sa.ForeignKeyConstraint(
        ["tenant_id"],
        ["tenants.tenant_id"],
        ondelete="CASCADE",
    )


def _audit_foreign_keys() -> list[sa.ForeignKeyConstraint]:
    return [
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
    ]


def upgrade() -> None:
    # --- the listing ----------------------------------------------------
    op.create_table(
        "ecommerce_products",
        _uuid_pk(),
        _tenant_id_column(),
        sa.Column("title", sa.String(length=140), nullable=False),
        sa.Column(
            "handle",
            sa.String(length=160),
            nullable=False,
            comment="URL slug; unique per tenant among live products.",
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("vendor", sa.String(length=120), nullable=True),
        sa.Column(
            "product_type",
            sa.String(length=80),
            nullable=True,
            comment="Free text on purpose: a shop sells categories no list holds.",
        ),
        sa.Column("collection", sa.String(length=120), nullable=True),
        sa.Column(
            "tags",
            ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column(
            "channel",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'shopify'"),
            comment="Primary storefront this product is published to.",
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'draft'"),
        ),
        sa.Column(
            "track_inventory",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "low_stock_threshold",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("5"),
        ),
        sa.Column(
            "requires_shipping",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "weight_unit",
            sa.String(length=10),
            nullable=False,
            server_default=sa.text("'kg'"),
        ),
        _created_at(),
        _updated_at(),
        *_audit_columns(),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        _tenant_foreign_key("ecommerce_products"),
        *_audit_foreign_keys(),
        sa.CheckConstraint(
            f"channel IN ({CHANNELS})",
            name="ck_ecommerce_products_channel",
        ),
        sa.CheckConstraint(
            f"status IN ({STATUSES})",
            name="ck_ecommerce_products_status",
        ),
        sa.CheckConstraint(
            f"weight_unit IN ({WEIGHT_UNITS})",
            name="ck_ecommerce_products_weight_unit",
        ),
        sa.CheckConstraint(
            "btrim(title) <> ''",
            name="ck_ecommerce_products_title_not_blank",
        ),
        sa.CheckConstraint(
            "handle ~ '^[a-z0-9]+(-[a-z0-9]+)*$'",
            name="ck_ecommerce_products_handle_slug",
        ),
        sa.CheckConstraint(
            "low_stock_threshold >= 0",
            name="ck_ecommerce_products_low_stock_non_negative",
        ),
    )

    # The storefront resolves /products/{handle}; a deleted product may release
    # its slug for reuse.
    op.execute(
        """
        CREATE UNIQUE INDEX uq_ecommerce_products_tenant_handle
        ON ecommerce_products (tenant_id, lower(handle))
        WHERE deleted_at IS NULL;
        """
    )
    op.create_index(
        "ix_ecommerce_products_tenant_status_created",
        "ecommerce_products",
        ["tenant_id", "status", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_ecommerce_products_tenant_updated",
        "ecommerce_products",
        ["tenant_id", sa.text("updated_at DESC")],
    )
    op.create_index(
        "ix_ecommerce_products_tenant_channel",
        "ecommerce_products",
        ["tenant_id", "channel"],
    )

    # --- option axes ("Size", "Colour") --------------------------------
    op.create_table(
        "ecommerce_product_options",
        _uuid_pk(),
        _tenant_id_column(),
        sa.Column("product_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "position",
            sa.SmallInteger(),
            nullable=False,
            comment="0-based axis order; the UI offers at most three.",
        ),
        sa.Column("name", sa.String(length=40), nullable=False),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["ecommerce_products.id"],
            ondelete="CASCADE",
        ),
        _tenant_foreign_key("ecommerce_product_options"),
        sa.UniqueConstraint(
            "product_id",
            "position",
            name="uq_ecommerce_product_options_position",
        ),
        sa.CheckConstraint(
            "position BETWEEN 0 AND 2",
            name="ck_ecommerce_product_options_position",
        ),
        sa.CheckConstraint(
            "btrim(name) <> ''",
            name="ck_ecommerce_product_options_name_not_blank",
        ),
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_ecommerce_product_options_tenant_product_name
        ON ecommerce_product_options (tenant_id, product_id, lower(name));
        """
    )

    op.create_table(
        "ecommerce_product_option_values",
        _uuid_pk(),
        _tenant_id_column(),
        sa.Column("option_id", UUID(as_uuid=True), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("value", sa.String(length=60), nullable=False),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["option_id"],
            ["ecommerce_product_options.id"],
            ondelete="CASCADE",
        ),
        _tenant_foreign_key("ecommerce_product_option_values"),
        sa.UniqueConstraint(
            "option_id",
            "position",
            name="uq_ecommerce_product_option_values_position",
        ),
        sa.CheckConstraint(
            "position >= 0",
            name="ck_ecommerce_product_option_values_position",
        ),
        sa.CheckConstraint(
            "btrim(value) <> ''",
            name="ck_ecommerce_product_option_values_value_not_blank",
        ),
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_ecommerce_product_option_values_tenant_option_value
        ON ecommerce_product_option_values (tenant_id, option_id, lower(value));
        """
    )

    # --- sellable variants ---------------------------------------------
    op.create_table(
        "ecommerce_product_variants",
        _uuid_pk(),
        _tenant_id_column(),
        sa.Column("product_id", UUID(as_uuid=True), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "sku",
            sa.String(length=64),
            nullable=False,
            comment="Unique per tenant, case-insensitively.",
        ),
        sa.Column("barcode", sa.String(length=64), nullable=True),
        sa.Column(
            "buy_price",
            sa.Numeric(14, 2),
            nullable=True,
            comment="Cost per item; never shown to the storefront.",
        ),
        sa.Column(
            "unit_price",
            sa.Numeric(14, 2),
            nullable=False,
            comment="Selling price (Shopify 'Price').",
        ),
        sa.Column(
            "compare_at_price",
            sa.Numeric(14, 2),
            nullable=True,
            comment="Was price; the struck-through offer (Shopify 'Compare at price').",
        ),
        sa.Column(
            "inventory_policy",
            sa.String(length=10),
            nullable=False,
            server_default=sa.text("'deny'"),
            comment="deny stops selling at zero; continue keeps taking backorders.",
        ),
        sa.Column("weight", sa.Numeric(10, 3), nullable=True),
        _created_at(),
        _updated_at(),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["ecommerce_products.id"],
            ondelete="CASCADE",
        ),
        _tenant_foreign_key("ecommerce_product_variants"),
        sa.UniqueConstraint(
            "product_id",
            "position",
            name="uq_ecommerce_product_variants_position",
        ),
        sa.CheckConstraint(
            "position >= 0",
            name="ck_ecommerce_product_variants_position",
        ),
        sa.CheckConstraint(
            "btrim(sku) <> ''",
            name="ck_ecommerce_product_variants_sku_not_blank",
        ),
        sa.CheckConstraint(
            f"inventory_policy IN ({INVENTORY_POLICIES})",
            name="ck_ecommerce_product_variants_inventory_policy",
        ),
        sa.CheckConstraint(
            "unit_price >= 0",
            name="ck_ecommerce_product_variants_unit_price_non_negative",
        ),
        sa.CheckConstraint(
            "buy_price IS NULL OR buy_price >= 0",
            name="ck_ecommerce_product_variants_buy_price_non_negative",
        ),
        sa.CheckConstraint(
            "weight IS NULL OR weight >= 0",
            name="ck_ecommerce_product_variants_weight_non_negative",
        ),
        # An "offer" that does not undercut the price would render a negative
        # discount, so the database refuses it instead of trusting the form.
        sa.CheckConstraint(
            "compare_at_price IS NULL OR compare_at_price > unit_price",
            name="ck_ecommerce_product_variants_compare_at_above_price",
        ),
    )
    # SKUs identify stock across the whole tenant, not just inside one product.
    op.execute(
        """
        CREATE UNIQUE INDEX uq_ecommerce_product_variants_tenant_sku
        ON ecommerce_product_variants (tenant_id, lower(sku));
        """
    )

    op.create_table(
        "ecommerce_variant_option_values",
        _tenant_id_column(),
        sa.Column("variant_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("option_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("option_value_id", UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["variant_id"],
            ["ecommerce_product_variants.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["option_id"],
            ["ecommerce_product_options.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["option_value_id"],
            ["ecommerce_product_option_values.id"],
            ondelete="CASCADE",
        ),
        _tenant_foreign_key("ecommerce_variant_option_values"),
        # One value per axis, and no value repeated on the same variant. The
        # service must also keep option_id and option_value_id on the same axis;
        # a row per axis cannot express that pairing in a plain CHECK.
        sa.UniqueConstraint(
            "variant_id",
            "option_value_id",
            name="uq_ecommerce_variant_option_values_value",
        ),
    )
    op.create_index(
        "ix_ecommerce_variant_option_values_option",
        "ecommerce_variant_option_values",
        ["tenant_id", "option_id"],
    )

    # --- gallery --------------------------------------------------------
    op.create_table(
        "ecommerce_product_media",
        _uuid_pk(),
        _tenant_id_column(),
        sa.Column("product_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "url",
            sa.String(length=2048),
            nullable=False,
            comment="Stored image reference; the API signs it for display.",
        ),
        sa.Column("alt_text", sa.String(length=255), nullable=True),
        sa.Column(
            "position",
            sa.SmallInteger(),
            nullable=False,
            comment="0 is the cover; the form caps the gallery at six.",
        ),
        _created_at(),
        _updated_at(),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["ecommerce_products.id"],
            ondelete="CASCADE",
        ),
        _tenant_foreign_key("ecommerce_product_media"),
        sa.UniqueConstraint(
            "product_id",
            "position",
            name="uq_ecommerce_product_media_position",
        ),
        sa.CheckConstraint(
            "position >= 0",
            name="ck_ecommerce_product_media_position",
        ),
        sa.CheckConstraint(
            "btrim(url) <> ''",
            name="ck_ecommerce_product_media_url_not_blank",
        ),
    )

    # --- stock: locations, levels, ledger -------------------------------
    op.create_table(
        "ecommerce_locations",
        _uuid_pk(),
        _tenant_id_column(),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "is_default",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
            comment="The location stock lands in when the caller names none.",
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
            comment="Retired locations keep their rows so the ledger stays whole.",
        ),
        _created_at(),
        _updated_at(),
        _tenant_foreign_key("ecommerce_locations"),
        sa.CheckConstraint(
            "btrim(name) <> ''",
            name="ck_ecommerce_locations_name_not_blank",
        ),
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_ecommerce_locations_tenant_name
        ON ecommerce_locations (tenant_id, lower(name));
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_ecommerce_locations_tenant_default
        ON ecommerce_locations (tenant_id)
        WHERE is_default;
        """
    )

    op.create_table(
        "ecommerce_inventory_levels",
        _tenant_id_column(),
        sa.Column("variant_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("location_id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "available",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="Sellable units here; the variant's quantity is the sum.",
        ),
        _updated_at(),
        sa.ForeignKeyConstraint(
            ["variant_id"],
            ["ecommerce_product_variants.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["ecommerce_locations.id"],
            ondelete="CASCADE",
        ),
        _tenant_foreign_key("ecommerce_inventory_levels"),
        sa.CheckConstraint(
            "available >= 0",
            name="ck_ecommerce_inventory_levels_available_non_negative",
        ),
    )
    op.create_index(
        "ix_ecommerce_inventory_levels_tenant_location",
        "ecommerce_inventory_levels",
        ["tenant_id", "location_id"],
    )

    op.create_table(
        "ecommerce_inventory_movements",
        _uuid_pk(),
        _tenant_id_column(),
        sa.Column("variant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("location_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "delta",
            sa.Integer(),
            nullable=False,
            comment="Signed change applied to the level; never zero.",
        ),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column(
            "reference",
            sa.String(length=120),
            nullable=True,
            comment="Order number, manual adjustment note or import batch.",
        ),
        sa.Column("note", sa.Text(), nullable=True),
        _created_at(),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["variant_id"],
            ["ecommerce_product_variants.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["ecommerce_locations.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        _tenant_foreign_key("ecommerce_inventory_movements"),
        sa.CheckConstraint(
            f"reason IN ({MOVEMENT_REASONS})",
            name="ck_ecommerce_inventory_movements_reason",
        ),
        sa.CheckConstraint(
            "delta <> 0",
            name="ck_ecommerce_inventory_movements_delta_non_zero",
        ),
    )
    op.create_index(
        "ix_ecommerce_inventory_movements_tenant_variant_created",
        "ecommerce_inventory_movements",
        ["tenant_id", "variant_id", sa.text("created_at DESC")],
    )

    # --- default location ----------------------------------------------
    # A tenant without a location cannot receive stock, so every tenant gets
    # one. The function is called from signup as well, keeping the starter
    # value in exactly one place.
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION seed_default_ecommerce_location(p_tenant_id text)
        RETURNS void
        LANGUAGE sql
        AS $function$
        INSERT INTO ecommerce_locations (tenant_id, name, is_default)
        VALUES (p_tenant_id, '{DEFAULT_LOCATION_NAME}', true)
        ON CONFLICT (tenant_id, lower(name)) DO NOTHING
        $function$;
        """
    )
    op.execute("SELECT seed_default_ecommerce_location(tenant_id) FROM tenants;")

    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY {table}_tenant_isolation_policy ON {table}
            FOR ALL
            USING (tenant_id = current_setting('app.current_tenant_id', true))
            WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
            """
        )
        # Every reader (catalogue, storefront sync, stock screens) resolves
        # tenant_id before touching these tables, so forcing the policy cannot
        # hide a legitimate row.
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")


def downgrade() -> None:
    for table in reversed(TENANT_TABLES):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
        op.execute(
            f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};"
        )
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    op.execute("DROP FUNCTION IF EXISTS seed_default_ecommerce_location(text);")

    op.drop_index(
        "ix_ecommerce_inventory_movements_tenant_variant_created",
        table_name="ecommerce_inventory_movements",
    )
    op.drop_table("ecommerce_inventory_movements")

    op.drop_index(
        "ix_ecommerce_inventory_levels_tenant_location",
        table_name="ecommerce_inventory_levels",
    )
    op.drop_table("ecommerce_inventory_levels")

    op.execute(
        "DROP INDEX IF EXISTS uq_ecommerce_locations_tenant_default;"
    )
    op.execute("DROP INDEX IF EXISTS uq_ecommerce_locations_tenant_name;")
    op.drop_table("ecommerce_locations")

    op.drop_table("ecommerce_product_media")

    op.drop_index(
        "ix_ecommerce_variant_option_values_option",
        table_name="ecommerce_variant_option_values",
    )
    op.drop_table("ecommerce_variant_option_values")

    op.execute("DROP INDEX IF EXISTS uq_ecommerce_product_variants_tenant_sku;")
    op.drop_table("ecommerce_product_variants")

    op.execute(
        "DROP INDEX IF EXISTS uq_ecommerce_product_option_values_tenant_option_value;"
    )
    op.drop_table("ecommerce_product_option_values")

    op.execute(
        "DROP INDEX IF EXISTS uq_ecommerce_product_options_tenant_product_name;"
    )
    op.drop_table("ecommerce_product_options")

    op.drop_index(
        "ix_ecommerce_products_tenant_channel",
        table_name="ecommerce_products",
    )
    op.drop_index(
        "ix_ecommerce_products_tenant_updated",
        table_name="ecommerce_products",
    )
    op.drop_index(
        "ix_ecommerce_products_tenant_status_created",
        table_name="ecommerce_products",
    )
    op.execute("DROP INDEX IF EXISTS uq_ecommerce_products_tenant_handle;")
    op.drop_table("ecommerce_products")

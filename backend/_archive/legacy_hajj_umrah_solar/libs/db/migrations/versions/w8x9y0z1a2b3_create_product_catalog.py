"""Add the tenant product catalogue.

Revision ID: w8x9y0z1a2b3
Revises: v7w8x9y0z1a2
Create Date: 2026-11-06

One ``products`` row per sellable item, with the five catalogue tabs
(panels / inverters / batteries / services / packages) discriminated by
``category``. Every field the create forms actually submit has a home:

* Fields required by a category's form are columns on ``products`` and are
  enforced with a category-conditional CHECK, so a panel cannot be stored
  without a rated power or a battery without a chemistry.
* Fields behind each form's optional "Additional info" section live in that
  category's 1:1 detail table, where they stay nullable.

Detail tables carry ``tenant_id`` as well as ``product_id`` so a row-level
security policy can be evaluated without joining ``products``.

``product_package_items`` is the composition table a package needs to be
quotable; today's package form only writes the summary ``spec`` string, so the
table is intentionally allowed to stay empty until the bundle editor ships.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, UUID


revision = "w8x9y0z1a2b3"
down_revision = "v7w8x9y0z1a2"
branch_labels = None
depends_on = None


PRODUCT_CATEGORIES = "'panels', 'inverters', 'batteries', 'services', 'packages'"
PRODUCT_STATUSES = "'active', 'inactive', 'draft', 'paused'"
SERVICE_CATEGORIES = (
    "'installation', 'system-design', 'site-survey', 'net-metering', "
    "'maintenance', 'cleaning', 'repair', 'monitoring', 'electrical-work', 'other'"
)
SERVICE_SUBCATEGORIES = (
    "'residential', 'commercial', 'industrial', 'agricultural', "
    "'solar-system-design', 'load-assessment', 'energy-audit', "
    "'rooftop-survey', 'site-inspection', 'feasibility-study', "
    "'application-documentation', 'approval-assistance', "
    "'preventive-maintenance', 'annual-maintenance-contract', "
    "'solar-panel-cleaning', 'inverter-repair', 'battery-repair', "
    "'system-troubleshooting', 'remote-monitoring', 'performance-analysis', "
    "'solar-wiring', 'earthing', 'protection-installation', 'custom-service'"
)
PRICING_TYPES = (
    "'fixed-price', 'per-kw', 'per-panel', 'per-visit', 'hourly', 'custom-quote'"
)

# Tables that get the tenant isolation policy, in creation order.
TENANT_TABLES = (
    "products",
    "product_panel_specs",
    "product_inverter_specs",
    "product_battery_specs",
    "product_service_specs",
    "product_images",
    "product_package_items",
)


def _tenant_columns() -> list[sa.Column]:
    """Columns every tenant-scoped catalogue table repeats."""
    return [
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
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
    ]


def _tenant_foreign_key(table: str) -> sa.ForeignKeyConstraint:
    """Cascade a tenant delete into its catalogue rows."""
    return sa.ForeignKeyConstraint(
        ["tenant_id"],
        ["tenants.tenant_id"],
        ondelete="CASCADE",
    )


def _create_detail_table(table: str, columns: list[sa.Column], check: str | None) -> None:
    """Create a 1:1 category detail table keyed by the parent product id."""
    op.create_table(
        table,
        sa.Column("product_id", UUID(as_uuid=True), primary_key=True),
        *_tenant_columns(),
        *columns,
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            ondelete="CASCADE",
        ),
        _tenant_foreign_key(table),
        *([sa.CheckConstraint(check, name=f"ck_{table}_values")] if check else []),
    )


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        *_tenant_columns(),
        # --- shared catalogue fields -------------------------------------
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("sku", sa.String(length=40), nullable=False),
        sa.Column("brand", sa.String(length=120), nullable=False),
        sa.Column("spec", sa.String(length=300), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'draft'"),
        ),
        sa.Column(
            "stock",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("unit_price", sa.Numeric(14, 2), nullable=False),
        sa.Column("buy_price", sa.Numeric(14, 2), nullable=True),
        # --- panels: rated power is a required main-form field -----------
        sa.Column("rated_power_w", sa.Integer(), nullable=True),
        # --- inverters: required main-form fields ------------------------
        sa.Column("rated_output_power_kw", sa.Numeric(10, 3), nullable=True),
        sa.Column("inverter_type", sa.String(length=20), nullable=True),
        sa.Column("phase_type", sa.String(length=20), nullable=True),
        # --- batteries: required main-form fields ------------------------
        sa.Column("battery_chemistry", sa.String(length=20), nullable=True),
        sa.Column("nominal_capacity_kwh", sa.Numeric(10, 3), nullable=True),
        sa.Column("nominal_voltage_v", sa.Numeric(10, 3), nullable=True),
        # --- services: required main-form fields -------------------------
        sa.Column("service_category", sa.String(length=40), nullable=True),
        sa.Column("service_subcategory", sa.String(length=40), nullable=True),
        sa.Column("pricing_type", sa.String(length=20), nullable=True),
        # --- audit --------------------------------------------------------
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        _tenant_foreign_key("products"),
        sa.CheckConstraint(
            f"category IN ({PRODUCT_CATEGORIES})",
            name="ck_products_category",
        ),
        sa.CheckConstraint(
            f"status IN ({PRODUCT_STATUSES})",
            name="ck_products_status",
        ),
        sa.CheckConstraint(
            "inverter_type IS NULL "
            "OR inverter_type IN ('on-grid', 'hybrid', 'off-grid', 'microinverter')",
            name="ck_products_inverter_type",
        ),
        sa.CheckConstraint(
            "phase_type IS NULL OR phase_type IN ('single-phase', 'three-phase')",
            name="ck_products_phase_type",
        ),
        sa.CheckConstraint(
            "battery_chemistry IS NULL OR battery_chemistry IN "
            "('lfp', 'lithium-ion', 'lead-acid', 'gel', 'agm', 'other')",
            name="ck_products_battery_chemistry",
        ),
        sa.CheckConstraint(
            f"service_category IS NULL OR service_category IN ({SERVICE_CATEGORIES})",
            name="ck_products_service_category",
        ),
        sa.CheckConstraint(
            "service_subcategory IS NULL OR service_subcategory IN "
            f"({SERVICE_SUBCATEGORIES})",
            name="ck_products_service_subcategory",
        ),
        sa.CheckConstraint(
            f"pricing_type IS NULL OR pricing_type IN ({PRICING_TYPES})",
            name="ck_products_pricing_type",
        ),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_products_name_not_blank"),
        sa.CheckConstraint("btrim(sku) <> ''", name="ck_products_sku_not_blank"),
        sa.CheckConstraint("btrim(brand) <> ''", name="ck_products_brand_not_blank"),
        sa.CheckConstraint("btrim(spec) <> ''", name="ck_products_spec_not_blank"),
        sa.CheckConstraint("stock >= 0", name="ck_products_stock_non_negative"),
        sa.CheckConstraint("unit_price >= 0", name="ck_products_unit_price_non_negative"),
        sa.CheckConstraint(
            "buy_price IS NULL OR buy_price >= 0",
            name="ck_products_buy_price_non_negative",
        ),
        # Values the create forms mark as required must be present, or the
        # form could produce a row the API then refuses to read back.
        sa.CheckConstraint(
            "("
            "category <> 'panels' OR ("
            "rated_power_w IS NOT NULL AND rated_power_w >= 0 "
            "AND buy_price IS NOT NULL"
            ")"
            ") AND ("
            "category <> 'inverters' OR ("
            "rated_output_power_kw IS NOT NULL AND rated_output_power_kw >= 0 "
            "AND inverter_type IS NOT NULL AND phase_type IS NOT NULL "
            "AND buy_price IS NOT NULL"
            ")"
            ") AND ("
            "category <> 'batteries' OR ("
            "battery_chemistry IS NOT NULL "
            "AND nominal_capacity_kwh IS NOT NULL AND nominal_capacity_kwh >= 0 "
            "AND nominal_voltage_v IS NOT NULL AND nominal_voltage_v >= 0 "
            "AND buy_price IS NOT NULL"
            ")"
            ") AND ("
            "category <> 'services' OR ("
            "service_category IS NOT NULL AND service_subcategory IS NOT NULL "
            "AND pricing_type IS NOT NULL "
            "AND description IS NOT NULL AND btrim(description) <> ''"
            ")"
            ")",
            name="ck_products_category_required_fields",
        ),
        # A custom-quoted service is priced per job, so it carries no amount.
        sa.CheckConstraint(
            "pricing_type IS DISTINCT FROM 'custom-quote' OR unit_price = 0",
            name="ck_products_custom_quote_has_no_price",
        ),
    )

    # A tenant cannot reuse a model number / SKU inside the same tab.
    op.execute(
        """
        CREATE UNIQUE INDEX uq_products_tenant_category_sku
        ON products (tenant_id, category, lower(sku))
        WHERE deleted_at IS NULL;
        """
    )
    op.create_index(
        "ix_products_tenant_category_status_created",
        "products",
        ["tenant_id", "category", "status", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_products_tenant_category_name",
        "products",
        ["tenant_id", "category", "name"],
    )
    op.create_index(
        "ix_products_tenant_category_updated",
        "products",
        ["tenant_id", "category", sa.text("updated_at DESC")],
    )
    op.create_index(
        "ix_products_tenant_category_brand",
        "products",
        ["tenant_id", "category", "brand"],
    )

    # --- panels: everything behind the "Additional info" toggle ---------
    _create_detail_table(
        "product_panel_specs",
        [
            sa.Column("cell_technology", sa.String(length=80), nullable=True),
            sa.Column("panel_type", sa.String(length=20), nullable=True),
            sa.Column("efficiency_pct", sa.Numeric(5, 2), nullable=True),
            sa.Column("dimensions", sa.String(length=80), nullable=True),
            sa.Column("weight_kg", sa.Numeric(8, 2), nullable=True),
            sa.Column("manufacturing_country", sa.String(length=80), nullable=True),
            sa.Column("voc_v", sa.Numeric(8, 2), nullable=True),
            sa.Column("vmp_v", sa.Numeric(8, 2), nullable=True),
            sa.Column("isc_a", sa.Numeric(8, 2), nullable=True),
            sa.Column("imp_a", sa.Numeric(8, 2), nullable=True),
            sa.Column("warranty", sa.String(length=120), nullable=True),
            sa.Column("datasheet_url", sa.String(length=2048), nullable=True),
        ],
        check=(
            "(panel_type IS NULL OR panel_type IN ('monofacial', 'bifacial')) AND "
            "(efficiency_pct IS NULL OR efficiency_pct BETWEEN 0 AND 100) AND "
            "(weight_kg IS NULL OR weight_kg >= 0) AND "
            "(voc_v IS NULL OR voc_v >= 0) AND "
            "(vmp_v IS NULL OR vmp_v >= 0) AND "
            "(isc_a IS NULL OR isc_a >= 0) AND "
            "(imp_a IS NULL OR imp_a >= 0)"
        ),
    )

    # --- inverters ------------------------------------------------------
    _create_detail_table(
        "product_inverter_specs",
        [
            sa.Column("max_pv_input_power_kw", sa.Numeric(10, 3), nullable=True),
            sa.Column("max_pv_input_voltage_v", sa.Numeric(10, 2), nullable=True),
            sa.Column("mppt_voltage_min_v", sa.Numeric(10, 2), nullable=True),
            sa.Column("mppt_voltage_max_v", sa.Numeric(10, 2), nullable=True),
            sa.Column("mppt_count", sa.Integer(), nullable=True),
            sa.Column("max_pv_input_current_a", sa.Numeric(8, 2), nullable=True),
            sa.Column(
                "battery_compatible",
                sa.Boolean(),
                nullable=True,
                comment="NULL means the installer never answered the question.",
            ),
            sa.Column("parallel_capable", sa.Boolean(), nullable=True),
            sa.Column("battery_chemistries", ARRAY(sa.Text()), nullable=True),
            sa.Column("battery_voltage_min_v", sa.Numeric(10, 2), nullable=True),
            sa.Column("battery_voltage_max_v", sa.Numeric(10, 2), nullable=True),
            sa.Column("max_charging_power_kw", sa.Numeric(10, 3), nullable=True),
            sa.Column("max_discharging_power_kw", sa.Numeric(10, 3), nullable=True),
            sa.Column("peak_efficiency_pct", sa.Numeric(5, 2), nullable=True),
            sa.Column("ip_rating", sa.String(length=20), nullable=True),
            sa.Column("warranty_years", sa.Integer(), nullable=True),
            sa.Column("manufacturing_country", sa.String(length=80), nullable=True),
            sa.Column("datasheet_url", sa.String(length=2048), nullable=True),
        ],
        check=(
            "(battery_chemistries IS NULL OR battery_chemistries <@ "
            "ARRAY['lfp', 'lithium-ion', 'lead-acid', 'gel', 'agm', 'other']::text[]) AND "
            "(ip_rating IS NULL OR ip_rating IN ('ip20', 'ip54', 'ip65', 'ip66', 'other')) AND "
            "(peak_efficiency_pct IS NULL OR peak_efficiency_pct BETWEEN 0 AND 100) AND "
            "(mppt_count IS NULL OR mppt_count >= 0) AND "
            "(warranty_years IS NULL OR warranty_years >= 0) AND "
            "(mppt_voltage_min_v IS NULL OR mppt_voltage_max_v IS NULL "
            "OR mppt_voltage_min_v <= mppt_voltage_max_v) AND "
            "(battery_voltage_min_v IS NULL OR battery_voltage_max_v IS NULL "
            "OR battery_voltage_min_v <= battery_voltage_max_v)"
        ),
    )

    # --- batteries ------------------------------------------------------
    _create_detail_table(
        "product_battery_specs",
        [
            sa.Column("usable_capacity_kwh", sa.Numeric(10, 3), nullable=True),
            sa.Column("depth_of_discharge_pct", sa.Numeric(5, 2), nullable=True),
            sa.Column("max_charging_current_a", sa.Numeric(8, 2), nullable=True),
            sa.Column("max_discharging_current_a", sa.Numeric(8, 2), nullable=True),
            sa.Column("max_charging_power_kw", sa.Numeric(10, 3), nullable=True),
            sa.Column("max_discharging_power_kw", sa.Numeric(10, 3), nullable=True),
            sa.Column("cycle_life", sa.Integer(), nullable=True),
            sa.Column("round_trip_efficiency_pct", sa.Numeric(5, 2), nullable=True),
            sa.Column("battery_type", sa.String(length=20), nullable=True),
            sa.Column("expandable", sa.Boolean(), nullable=True),
            sa.Column("max_expandable_units", sa.Integer(), nullable=True),
            sa.Column("warranty_years", sa.Integer(), nullable=True),
            sa.Column("operating_temperature_min_c", sa.Numeric(5, 1), nullable=True),
            sa.Column("operating_temperature_max_c", sa.Numeric(5, 1), nullable=True),
            # Picked from the inverter tab, so these are model numbers (SKUs).
            sa.Column("compatible_inverter_models", ARRAY(sa.Text()), nullable=True),
            sa.Column("communication_protocols", ARRAY(sa.Text()), nullable=True),
            sa.Column("manufacturing_country", sa.String(length=80), nullable=True),
            sa.Column("datasheet_url", sa.String(length=2048), nullable=True),
        ],
        check=(
            "(depth_of_discharge_pct IS NULL OR depth_of_discharge_pct BETWEEN 0 AND 100) AND "
            "(round_trip_efficiency_pct IS NULL OR round_trip_efficiency_pct BETWEEN 0 AND 100) AND "
            "(battery_type IS NULL OR battery_type IN "
            "('wall-mounted', 'rack-mounted', 'floor-standing', 'other')) AND "
            "(communication_protocols IS NULL OR communication_protocols <@ "
            "ARRAY['can', 'rs485', 'other']::text[]) AND "
            "(cycle_life IS NULL OR cycle_life >= 0) AND "
            "(max_expandable_units IS NULL OR max_expandable_units >= 0) AND "
            "(warranty_years IS NULL OR warranty_years >= 0) AND "
            "(operating_temperature_min_c IS NULL OR operating_temperature_max_c IS NULL "
            "OR operating_temperature_min_c <= operating_temperature_max_c)"
        ),
    )

    # --- services -------------------------------------------------------
    _create_detail_table(
        "product_service_specs",
        [
            sa.Column("customer_types", ARRAY(sa.Text()), nullable=True),
            sa.Column("system_types", ARRAY(sa.Text()), nullable=True),
            sa.Column("min_system_capacity_kw", sa.Numeric(10, 3), nullable=True),
            sa.Column("max_system_capacity_kw", sa.Numeric(10, 3), nullable=True),
            # Free text: crews can add cities that are not in the picker list.
            sa.Column("service_areas", ARRAY(sa.Text()), nullable=True),
            sa.Column("estimated_duration", sa.Numeric(10, 2), nullable=True),
            sa.Column("duration_unit", sa.String(length=10), nullable=True),
            sa.Column("workmanship_warranty", sa.Numeric(10, 2), nullable=True),
            sa.Column("warranty_unit", sa.String(length=10), nullable=True),
            sa.Column("additional_terms", sa.Text(), nullable=True),
        ],
        check=(
            "(customer_types IS NULL OR customer_types <@ "
            "ARRAY['residential', 'commercial', 'industrial', 'agricultural']::text[]) AND "
            "(system_types IS NULL OR system_types <@ "
            "ARRAY['on-grid', 'hybrid', 'off-grid']::text[]) AND "
            "(duration_unit IS NULL OR duration_unit IN ('hours', 'days')) AND "
            "(warranty_unit IS NULL OR warranty_unit IN ('months', 'years')) AND "
            "(estimated_duration IS NULL OR estimated_duration >= 0) AND "
            "(workmanship_warranty IS NULL OR workmanship_warranty >= 0) AND "
            "(min_system_capacity_kw IS NULL OR min_system_capacity_kw >= 0) AND "
            "(max_system_capacity_kw IS NULL OR max_system_capacity_kw >= 0) AND "
            "(min_system_capacity_kw IS NULL OR max_system_capacity_kw IS NULL "
            "OR min_system_capacity_kw <= max_system_capacity_kw)"
        ),
    )

    # --- galleries (and the panel form's single image) ------------------
    op.create_table(
        "product_images",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        *_tenant_columns(),
        sa.Column("product_id", UUID(as_uuid=True), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=False),
        # 0 is the cover; the forms cap galleries at 6 images.
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        _tenant_foreign_key("product_images"),
        sa.UniqueConstraint("product_id", "position", name="uq_product_images_position"),
        sa.CheckConstraint("position >= 0", name="ck_product_images_position"),
    )

    # --- package composition -------------------------------------------
    op.create_table(
        "product_package_items",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        *_tenant_columns(),
        sa.Column("package_id", UUID(as_uuid=True), nullable=False),
        sa.Column("component_product_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "quantity",
            sa.Numeric(12, 3),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.ForeignKeyConstraint(["package_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["component_product_id"],
            ["products.id"],
            ondelete="RESTRICT",
        ),
        _tenant_foreign_key("product_package_items"),
        sa.UniqueConstraint(
            "package_id",
            "component_product_id",
            name="uq_product_package_items_component",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_product_package_items_quantity"),
        sa.CheckConstraint(
            "package_id <> component_product_id",
            name="ck_product_package_items_no_self_reference",
        ),
    )
    op.create_index(
        "ix_product_package_items_component",
        "product_package_items",
        ["component_product_id"],
    )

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
        # Every reader (catalogue, quotes, invoices, packages) resolves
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

    op.drop_index("ix_product_package_items_component", "product_package_items")
    op.drop_table("product_package_items")
    op.drop_table("product_images")
    op.drop_table("product_service_specs")
    op.drop_table("product_battery_specs")
    op.drop_table("product_inverter_specs")
    op.drop_table("product_panel_specs")

    op.drop_index("ix_products_tenant_category_brand", "products")
    op.drop_index("ix_products_tenant_category_updated", "products")
    op.drop_index("ix_products_tenant_category_name", "products")
    op.drop_index("ix_products_tenant_category_status_created", "products")
    op.execute("DROP INDEX IF EXISTS uq_products_tenant_category_sku;")
    op.drop_table("products")

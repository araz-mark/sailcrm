"""Catalogue enums and the values the database CHECK constraints accept.

Every value here is copied verbatim from
``frontend/src/features/products/types.ts`` / ``catalog.ts`` and from migration
``w8x9y0z1a2b3``. Keeping the three in lockstep means no category value ever
needs translating between the form, the API and the table.
"""

from __future__ import annotations

from enum import Enum


class ProductCategory(str, Enum):
    """One catalogue tab per product group in the sidebar."""

    PANELS = "panels"
    INVERTERS = "inverters"
    BATTERIES = "batteries"
    SERVICES = "services"
    PACKAGES = "packages"


class ProductStatus(str, Enum):
    """Values accepted by ``ck_products_status``."""

    ACTIVE = "active"
    INACTIVE = "inactive"
    DRAFT = "draft"
    PAUSED = "paused"


class InverterType(str, Enum):
    """Values accepted by ``ck_products_inverter_type``."""

    ON_GRID = "on-grid"
    HYBRID = "hybrid"
    OFF_GRID = "off-grid"
    MICROINVERTER = "microinverter"


class PhaseType(str, Enum):
    """Values accepted by ``ck_products_phase_type``."""

    SINGLE_PHASE = "single-phase"
    THREE_PHASE = "three-phase"


class PanelType(str, Enum):
    """Values accepted by the ``product_panel_specs`` CHECK."""

    MONOFACIAL = "monofacial"
    BIFACIAL = "bifacial"


class BatteryChemistry(str, Enum):
    """Values accepted by ``ck_products_battery_chemistry``."""

    LFP = "lfp"
    LITHIUM_ION = "lithium-ion"
    LEAD_ACID = "lead-acid"
    GEL = "gel"
    AGM = "agm"
    OTHER = "other"


class BatteryType(str, Enum):
    """Values accepted by the ``product_battery_specs`` CHECK."""

    WALL_MOUNTED = "wall-mounted"
    RACK_MOUNTED = "rack-mounted"
    FLOOR_STANDING = "floor-standing"
    OTHER = "other"


class CommunicationProtocol(str, Enum):
    """Values accepted by the ``communication_protocols`` CHECK."""

    CAN = "can"
    RS485 = "rs485"
    OTHER = "other"


class IpRating(str, Enum):
    """Values accepted by the ``product_inverter_specs`` CHECK."""

    IP20 = "ip20"
    IP54 = "ip54"
    IP65 = "ip65"
    IP66 = "ip66"
    OTHER = "other"


class ServiceCategory(str, Enum):
    """Values accepted by ``ck_products_service_category``."""

    INSTALLATION = "installation"
    SYSTEM_DESIGN = "system-design"
    SITE_SURVEY = "site-survey"
    NET_METERING = "net-metering"
    MAINTENANCE = "maintenance"
    CLEANING = "cleaning"
    REPAIR = "repair"
    MONITORING = "monitoring"
    ELECTRICAL_WORK = "electrical-work"
    OTHER = "other"


class ServiceSubcategory(str, Enum):
    """Values accepted by ``ck_products_service_subcategory``."""

    RESIDENTIAL = "residential"
    COMMERCIAL = "commercial"
    INDUSTRIAL = "industrial"
    AGRICULTURAL = "agricultural"
    SOLAR_SYSTEM_DESIGN = "solar-system-design"
    LOAD_ASSESSMENT = "load-assessment"
    ENERGY_AUDIT = "energy-audit"
    ROOFTOP_SURVEY = "rooftop-survey"
    SITE_INSPECTION = "site-inspection"
    FEASIBILITY_STUDY = "feasibility-study"
    APPLICATION_DOCUMENTATION = "application-documentation"
    APPROVAL_ASSISTANCE = "approval-assistance"
    PREVENTIVE_MAINTENANCE = "preventive-maintenance"
    ANNUAL_MAINTENANCE_CONTRACT = "annual-maintenance-contract"
    SOLAR_PANEL_CLEANING = "solar-panel-cleaning"
    INVERTER_REPAIR = "inverter-repair"
    BATTERY_REPAIR = "battery-repair"
    SYSTEM_TROUBLESHOOTING = "system-troubleshooting"
    REMOTE_MONITORING = "remote-monitoring"
    PERFORMANCE_ANALYSIS = "performance-analysis"
    SOLAR_WIRING = "solar-wiring"
    EARTHING = "earthing"
    PROTECTION_INSTALLATION = "protection-installation"
    CUSTOM_SERVICE = "custom-service"


class ServicePricingType(str, Enum):
    """Values accepted by ``ck_products_pricing_type``.

    ``CUSTOM_QUOTE`` is priced per job, so ``ck_products_custom_quote_has_no_price``
    keeps its ``unit_price`` at zero.
    """

    FIXED_PRICE = "fixed-price"
    PER_KW = "per-kw"
    PER_PANEL = "per-panel"
    PER_VISIT = "per-visit"
    HOURLY = "hourly"
    CUSTOM_QUOTE = "custom-quote"


class CustomerType(str, Enum):
    """Values accepted by the ``customer_types`` CHECK."""

    RESIDENTIAL = "residential"
    COMMERCIAL = "commercial"
    INDUSTRIAL = "industrial"
    AGRICULTURAL = "agricultural"


class SystemType(str, Enum):
    """Values accepted by the ``system_types`` CHECK."""

    ON_GRID = "on-grid"
    HYBRID = "hybrid"
    OFF_GRID = "off-grid"


class DurationUnit(str, Enum):
    """Values accepted by the ``duration_unit`` CHECK."""

    HOURS = "hours"
    DAYS = "days"


class WarrantyUnit(str, Enum):
    """Values accepted by the ``warranty_unit`` CHECK."""

    MONTHS = "months"
    YEARS = "years"


# Category -> its 1:1 detail table. Packages have no detail table.
CATEGORY_DETAIL_TABLES: dict[str, str] = {
    ProductCategory.PANELS.value: "product_panel_specs",
    ProductCategory.INVERTERS.value: "product_inverter_specs",
    ProductCategory.BATTERIES.value: "product_battery_specs",
    ProductCategory.SERVICES.value: "product_service_specs",
}

# Labels mirror ``inverterTypeOptions`` / ``phaseTypeOptions`` in catalog.ts so
# the stored "Rating" line matches what the form previewed.
INVERTER_TYPE_LABELS: dict[str, str] = {
    InverterType.ON_GRID.value: "On-Grid",
    InverterType.HYBRID.value: "Hybrid",
    InverterType.OFF_GRID.value: "Off-Grid",
    InverterType.MICROINVERTER.value: "Microinverter",
}

PHASE_TYPE_LABELS: dict[str, str] = {
    PhaseType.SINGLE_PHASE.value: "Single Phase",
    PhaseType.THREE_PHASE.value: "Three Phase",
}

# Mirrors ``batteryChemistryOptions`` in catalog.ts so the stored "Storage"
# line matches what the form previewed.
BATTERY_CHEMISTRY_LABELS: dict[str, str] = {
    BatteryChemistry.LFP.value: "LiFePO₄ (LFP)",
    BatteryChemistry.LITHIUM_ION.value: "Lithium-ion (Other)",
    BatteryChemistry.LEAD_ACID.value: "Lead-acid",
    BatteryChemistry.GEL.value: "Gel",
    BatteryChemistry.AGM.value: "AGM",
    BatteryChemistry.OTHER.value: "Other",
}

# Sub-categories each service category offers; mirrors
# ``serviceSubcategoryOptions`` in catalog.ts so the form's dependency (the
# sub-category list follows the chosen category) is also enforced server-side.
SERVICE_SUBCATEGORY_BY_CATEGORY: dict[str, tuple[str, ...]] = {
    ServiceCategory.INSTALLATION.value: (
        ServiceSubcategory.RESIDENTIAL.value,
        ServiceSubcategory.COMMERCIAL.value,
        ServiceSubcategory.INDUSTRIAL.value,
        ServiceSubcategory.AGRICULTURAL.value,
    ),
    ServiceCategory.SYSTEM_DESIGN.value: (
        ServiceSubcategory.SOLAR_SYSTEM_DESIGN.value,
        ServiceSubcategory.LOAD_ASSESSMENT.value,
        ServiceSubcategory.ENERGY_AUDIT.value,
    ),
    ServiceCategory.SITE_SURVEY.value: (
        ServiceSubcategory.ROOFTOP_SURVEY.value,
        ServiceSubcategory.SITE_INSPECTION.value,
        ServiceSubcategory.FEASIBILITY_STUDY.value,
    ),
    ServiceCategory.NET_METERING.value: (
        ServiceSubcategory.APPLICATION_DOCUMENTATION.value,
        ServiceSubcategory.APPROVAL_ASSISTANCE.value,
    ),
    ServiceCategory.MAINTENANCE.value: (
        ServiceSubcategory.PREVENTIVE_MAINTENANCE.value,
        ServiceSubcategory.ANNUAL_MAINTENANCE_CONTRACT.value,
    ),
    ServiceCategory.CLEANING.value: (ServiceSubcategory.SOLAR_PANEL_CLEANING.value,),
    ServiceCategory.REPAIR.value: (
        ServiceSubcategory.INVERTER_REPAIR.value,
        ServiceSubcategory.BATTERY_REPAIR.value,
        ServiceSubcategory.SYSTEM_TROUBLESHOOTING.value,
    ),
    ServiceCategory.MONITORING.value: (
        ServiceSubcategory.REMOTE_MONITORING.value,
        ServiceSubcategory.PERFORMANCE_ANALYSIS.value,
    ),
    ServiceCategory.ELECTRICAL_WORK.value: (
        ServiceSubcategory.SOLAR_WIRING.value,
        ServiceSubcategory.EARTHING.value,
        ServiceSubcategory.PROTECTION_INSTALLATION.value,
    ),
    ServiceCategory.OTHER.value: (ServiceSubcategory.CUSTOM_SERVICE.value,),
}

# Labels mirror ``serviceSubcategoryOptions`` / ``servicePricingTypeOptions`` in
# catalog.ts so the stored "Scope" line matches what the form previewed.
SERVICE_SUBCATEGORY_LABELS: dict[str, str] = {
    ServiceSubcategory.RESIDENTIAL.value: "Residential",
    ServiceSubcategory.COMMERCIAL.value: "Commercial",
    ServiceSubcategory.INDUSTRIAL.value: "Industrial",
    ServiceSubcategory.AGRICULTURAL.value: "Agricultural",
    ServiceSubcategory.SOLAR_SYSTEM_DESIGN.value: "Solar System Design",
    ServiceSubcategory.LOAD_ASSESSMENT.value: "Load Assessment",
    ServiceSubcategory.ENERGY_AUDIT.value: "Energy Audit",
    ServiceSubcategory.ROOFTOP_SURVEY.value: "Rooftop Survey",
    ServiceSubcategory.SITE_INSPECTION.value: "Site Inspection",
    ServiceSubcategory.FEASIBILITY_STUDY.value: "Feasibility Study",
    ServiceSubcategory.APPLICATION_DOCUMENTATION.value: "Application & Documentation",
    ServiceSubcategory.APPROVAL_ASSISTANCE.value: "Approval Assistance",
    ServiceSubcategory.PREVENTIVE_MAINTENANCE.value: "Preventive Maintenance",
    ServiceSubcategory.ANNUAL_MAINTENANCE_CONTRACT.value: "Annual Maintenance Contract (AMC)",
    ServiceSubcategory.SOLAR_PANEL_CLEANING.value: "Solar Panel Cleaning",
    ServiceSubcategory.INVERTER_REPAIR.value: "Inverter Repair",
    ServiceSubcategory.BATTERY_REPAIR.value: "Battery Repair",
    ServiceSubcategory.SYSTEM_TROUBLESHOOTING.value: "System Troubleshooting",
    ServiceSubcategory.REMOTE_MONITORING.value: "Remote Monitoring",
    ServiceSubcategory.PERFORMANCE_ANALYSIS.value: "Performance Analysis",
    ServiceSubcategory.SOLAR_WIRING.value: "Solar Wiring",
    ServiceSubcategory.EARTHING.value: "Earthing",
    ServiceSubcategory.PROTECTION_INSTALLATION.value: "Protection Installation",
    ServiceSubcategory.CUSTOM_SERVICE.value: "Custom Service",
}

SERVICE_PRICING_TYPE_LABELS: dict[str, str] = {
    ServicePricingType.FIXED_PRICE.value: "Fixed Price",
    ServicePricingType.PER_KW.value: "Per kW",
    ServicePricingType.PER_PANEL.value: "Per Panel",
    ServicePricingType.PER_VISIT.value: "Per Visit",
    ServicePricingType.HOURLY.value: "Hourly",
    ServicePricingType.CUSTOM_QUOTE.value: "Custom Quote",
}

# Sort keys arrive as values, which the frontend casing transform leaves
# untouched (``transform.ts`` only rewrites keys) — accept both spellings.
PRODUCT_SORT_COLUMNS: dict[str, str] = {
    "name": "name",
    "unitprice": "unit_price",
    "unit_price": "unit_price",
    "stock": "stock",
    "updatedat": "updated_at",
    "updated_at": "updated_at",
}
DEFAULT_SORT_COLUMN = "name"

DEFAULT_PAGE_SIZE = 10
MAX_PAGE_SIZE = 100

# Mirrors ProductImageUpload.tsx; the gallery persists once an upload endpoint ships.
MAX_GALLERY_IMAGES = 6
MAX_IMAGE_BYTES = 5 * 1024 * 1024

# Position of the cover row in ``product_images``; the panel form's single
# image URL is stored there because its detail table has no URL column.
COVER_IMAGE_POSITION = 0


# --- ecommerce (shop storefront) ------------------------------------------
# Values copied verbatim from frontend/src/features/ecommerce/types.ts and
# migration a1b2c3d4e5f7, like the catalogue enums above.


class EcommerceChannel(str, Enum):
    """Values accepted by ``ck_ecommerce_products_channel``."""

    SHOPIFY = "shopify"
    WOOCOMMERCE = "woocommerce"
    CUSTOM = "custom"


class EcommerceStatus(str, Enum):
    """Values accepted by ``ck_ecommerce_products_status``."""

    ACTIVE = "active"
    DRAFT = "draft"
    ARCHIVED = "archived"


class InventoryPolicy(str, Enum):
    """Shopify's "continue selling when out of stock" flag."""

    DENY = "deny"
    CONTINUE = "continue"


class WeightUnit(str, Enum):
    """Values accepted by ``ck_ecommerce_products_weight_unit``."""

    KG = "kg"
    G = "g"
    LB = "lb"
    OZ = "oz"


class InventoryState(str, Enum):
    """Derived stock states the shop filter bar offers."""

    IN = "in"
    LOW = "low"
    OUT = "out"


# Mirrors features/ecommerce/catalog.ts and the migration's limits.
MAX_PRODUCT_OPTIONS = 3
MAX_ECOMMERCE_VARIANTS = 100
DEFAULT_LOW_STOCK_THRESHOLD = 5

# The ledger reason every stock edit from the product form is recorded under;
# must stay inside ``ck_ecommerce_inventory_movements_reason``.
ECOMMERCE_MOVEMENT_REASON = "manual"

# Seeded by ``seed_default_ecommerce_location``; the service creates it only if
# a tenant somehow has none.
DEFAULT_LOCATION_NAME = "Main location"

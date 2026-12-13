"""Frozen value objects for catalogue rows.

Services and repositories exchange these; routers convert the API schemas into
them, so no business logic depends on Pydantic.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID


@dataclass(frozen=True)
class Product:
    """The shared, category-independent part of a ``products`` row."""

    category: str
    name: str
    sku: str
    brand: str
    spec: str
    unit_price: Decimal
    buy_price: Optional[Decimal]
    stock: int
    status: str
    description: Optional[str] = None


@dataclass(frozen=True)
class InverterDetails:
    """Inverter values: the three required base columns plus the optional block.

    ``description`` is not repeated here; it is stored on ``products`` and
    re-attached when a response is built.
    """

    rated_output_power: Decimal
    inverter_type: str
    phase_type: str
    max_pv_input_power: Optional[Decimal] = None
    max_pv_input_voltage: Optional[Decimal] = None
    mppt_voltage_min: Optional[Decimal] = None
    mppt_voltage_max: Optional[Decimal] = None
    mppt_count: Optional[int] = None
    max_pv_input_current: Optional[Decimal] = None
    battery_compatible: Optional[bool] = None
    parallel_capable: Optional[bool] = None
    battery_chemistries: Optional[tuple[str, ...]] = None
    battery_voltage_min: Optional[Decimal] = None
    battery_voltage_max: Optional[Decimal] = None
    max_charging_power: Optional[Decimal] = None
    max_discharging_power: Optional[Decimal] = None
    peak_efficiency: Optional[Decimal] = None
    ip_rating: Optional[str] = None
    warranty_years: Optional[int] = None
    manufacturing_country: Optional[str] = None
    datasheet_url: Optional[str] = None


@dataclass(frozen=True)
class PanelDetails:
    """Panel values: the rated power on the base row plus the optional block.

    ``rated_power`` is always present because the category-conditional CHECK
    demands ``rated_power_w`` for a panel. ``image_url`` is the cover row of
    ``product_images``, not a detail-table column, and ``description`` stays on
    ``products`` like every other category's.
    """

    rated_power: int
    cell_technology: Optional[str] = None
    panel_type: Optional[str] = None
    efficiency: Optional[Decimal] = None
    dimensions: Optional[str] = None
    weight: Optional[Decimal] = None
    manufacturing_country: Optional[str] = None
    voc: Optional[Decimal] = None
    vmp: Optional[Decimal] = None
    isc: Optional[Decimal] = None
    imp: Optional[Decimal] = None
    warranty: Optional[str] = None
    image_url: Optional[str] = None
    datasheet_url: Optional[str] = None


@dataclass(frozen=True)
class BatteryDetails:
    """Battery values: the three required base columns plus the optional block.

    ``chemistry``, ``nominal_capacity`` and ``nominal_voltage`` are always
    present because the category-conditional CHECK demands them for a battery,
    the same way ``rated_power`` is for a panel. ``images`` is the gallery the
    form collects, but only the first entry is persisted — as the cover row of
    ``product_images`` — because the detail table has no URL column.
    """

    chemistry: str
    nominal_capacity: Decimal
    nominal_voltage: Decimal
    usable_capacity: Optional[Decimal] = None
    depth_of_discharge: Optional[Decimal] = None
    max_charging_current: Optional[Decimal] = None
    max_discharging_current: Optional[Decimal] = None
    max_charging_power: Optional[Decimal] = None
    max_discharging_power: Optional[Decimal] = None
    cycle_life: Optional[int] = None
    round_trip_efficiency: Optional[Decimal] = None
    battery_type: Optional[str] = None
    expandable: Optional[bool] = None
    max_expandable_units: Optional[int] = None
    warranty_years: Optional[int] = None
    operating_temperature_min: Optional[Decimal] = None
    operating_temperature_max: Optional[Decimal] = None
    compatible_inverter_models: Optional[tuple[str, ...]] = None
    communication_protocols: Optional[tuple[str, ...]] = None
    manufacturing_country: Optional[str] = None
    images: Optional[tuple[str, ...]] = None
    datasheet_url: Optional[str] = None


@dataclass(frozen=True)
class ServiceDetails:
    """Service values: the three required base columns plus the optional scope block.

    ``service_category``, ``service_subcategory`` and ``pricing_type`` are always
    present because the category-conditional CHECK demands them for a service,
    the same way ``rated_power`` is for a panel. The description is not repeated
    here: it is stored on ``products`` and re-attached when a response is built.
    ``images`` is the gallery the form collects, but only the first entry is
    persisted — as the cover row of ``product_images`` — because the detail table
    has no URL column.
    """

    service_category: str
    service_subcategory: str
    pricing_type: str
    customer_types: Optional[tuple[str, ...]] = None
    system_types: Optional[tuple[str, ...]] = None
    min_system_capacity: Optional[Decimal] = None
    max_system_capacity: Optional[Decimal] = None
    service_areas: Optional[tuple[str, ...]] = None
    estimated_duration: Optional[Decimal] = None
    duration_unit: Optional[str] = None
    warranty: Optional[Decimal] = None
    warranty_unit: Optional[str] = None
    additional_terms: Optional[str] = None
    images: Optional[tuple[str, ...]] = None


@dataclass(frozen=True)
class PackageDetails:
    """Package values: the "Includes" line on the base row plus the cover image.

    A package has no detail table — it is a bundle of other catalogue rows, and
    everything the current form captures fits on ``products`` itself. ``spec``
    is the free-text includes line (``ck_products_spec_not_blank`` demands it)
    and ``image_url`` is the cover row of ``product_images``.
    """

    spec: str
    image_url: Optional[str] = None


@dataclass(frozen=True)
class ProductInput:
    """A validated create/update request, already converted from the API schema."""

    product: Product
    inverter: Optional[InverterDetails] = None
    panel: Optional[PanelDetails] = None
    battery: Optional[BatteryDetails] = None
    service: Optional[ServiceDetails] = None
    package: Optional[PackageDetails] = None


@dataclass(frozen=True)
class ProductAggregate:
    """A stored product plus its optional category detail block."""

    id: UUID
    product: Product
    created_at: datetime
    updated_at: datetime
    inverter: Optional[InverterDetails] = None
    panel: Optional[PanelDetails] = None
    battery: Optional[BatteryDetails] = None
    service: Optional[ServiceDetails] = None
    package: Optional[PackageDetails] = None


@dataclass(frozen=True)
class ImageUploadFile:
    """A catalogue image, already read off the request and not yet validated."""

    filename: str
    content_type: Optional[str]
    content: bytes


@dataclass(frozen=True)
class StoredImage:
    """Persisted object key plus the URL a browser can render."""

    storage_key: str
    display_url: str


@dataclass(frozen=True)
class ProductBrand:
    """One manufacturer/brand name a tenant keeps for one catalogue tab.

    The table is a picker source only: ``products.brand`` stores the name as
    plain text, so renaming or hiding a brand never rewrites sold products.
    """

    id: UUID
    category: str
    name: str
    is_active: bool


@dataclass(frozen=True)
class ProductBrandPatch:
    """The editable half of a brand; ``None`` means "leave it alone"."""

    name: Optional[str] = None
    is_active: Optional[bool] = None


@dataclass(frozen=True)
class ProductQuery:
    """The normalised list filter for one catalogue tab."""

    tenant_id: str
    category: str
    status: Optional[str] = None
    brand: Optional[str] = None
    search: Optional[str] = None
    sort: str = "name"
    order: str = "asc"
    page: int = 1
    page_size: int = 10


@dataclass(frozen=True)
class ProductPage:
    """One page of aggregates plus the unpaged total."""

    items: tuple[ProductAggregate, ...]
    total: int


# --- ecommerce (shop storefront) ------------------------------------------
# A shop product is not a ``products`` row: price, SKU and stock live on its
# variants, so it gets its own value objects and its own service.


@dataclass(frozen=True)
class EcommerceOption:
    """One axis of the variant matrix, e.g. ``Size`` -> ``("S", "M", "L")``."""

    name: str
    values: tuple[str, ...]


@dataclass(frozen=True)
class EcommerceVariantInput:
    """One variant as the form submits it; ``id`` is only set when it exists."""

    option_values: tuple[str, ...]
    sku: str
    unit_price: Decimal
    inventory_quantity: int = 0
    inventory_policy: str = "deny"
    id: Optional[UUID] = None
    barcode: Optional[str] = None
    buy_price: Optional[Decimal] = None
    compare_at_price: Optional[Decimal] = None
    weight: Optional[Decimal] = None


@dataclass(frozen=True)
class EcommerceVariant:
    """One stored variant, with its stock already summed across locations."""

    id: UUID
    option_values: tuple[str, ...]
    sku: str
    unit_price: Decimal
    inventory_quantity: int
    inventory_policy: str
    barcode: Optional[str] = None
    buy_price: Optional[Decimal] = None
    compare_at_price: Optional[Decimal] = None
    weight: Optional[Decimal] = None


@dataclass(frozen=True)
class EcommerceProductInput:
    """A validated create/update request, converted from the API schema."""

    title: str
    channel: str
    status: str
    options: tuple[EcommerceOption, ...]
    variants: tuple[EcommerceVariantInput, ...]
    tags: tuple[str, ...] = ()
    images: tuple[str, ...] = ()
    handle: Optional[str] = None
    description: Optional[str] = None
    vendor: Optional[str] = None
    product_type: Optional[str] = None
    collection: Optional[str] = None
    track_inventory: bool = True
    low_stock_threshold: int = 5
    requires_shipping: bool = True
    weight_unit: str = "kg"


@dataclass(frozen=True)
class EcommerceProduct:
    """A stored shop product.

    ``images`` holds browser-ready URLs by the time the service returns it;
    the database keeps the object keys and the adapter signs them on read.
    """

    id: UUID
    title: str
    handle: str
    channel: str
    status: str
    options: tuple[EcommerceOption, ...]
    variants: tuple[EcommerceVariant, ...]
    images: tuple[str, ...]
    tags: tuple[str, ...]
    track_inventory: bool
    low_stock_threshold: int
    requires_shipping: bool
    weight_unit: str
    updated_at: datetime
    description: Optional[str] = None
    vendor: Optional[str] = None
    product_type: Optional[str] = None
    collection: Optional[str] = None


@dataclass(frozen=True)
class EcommerceQuery:
    """The normalised shop list filter."""

    tenant_id: str
    status: Optional[str] = None
    channel: Optional[str] = None
    stock: Optional[str] = None
    search: Optional[str] = None
    sort: str = "title"
    order: str = "asc"
    page: int = 1
    page_size: int = 10


@dataclass(frozen=True)
class EcommercePage:
    """One page of shop products plus the unpaged total."""

    items: tuple[EcommerceProduct, ...]
    total: int

"""HTTP routes for the tenant product catalogue.

Public surface (all under ``/api/v1/products``)::

    GET    ""                       list one category, page/page_size paginated
    GET    "/brands"                the tenant's manufacturer list for one tab
    POST   "/brands"                add a manufacturer/brand name
    PATCH  "/brands/{brand_id}"      rename or hide one brand
    DELETE "/brands/{brand_id}"      remove one brand from the pickers
    POST   ""                       create (body discriminated by ``category``)
    POST   "/images"                upload a catalogue image for the form
    GET    "/{product_id}"          detail incl. the category block
    PUT    "/{product_id}"          update
    DELETE "/{product_id}"          soft delete

The shop catalogue (``/api/v1/ecommerce/products``) is a separate table set, so
it keeps its own router in ``api/ecommerce.py``; it is included here so the
gateway keeps re-exporting this one module.

Handlers stay thin: resolve ``tenant_id`` / ``user_id`` from
``get_current_user``, convert Pydantic to domain objects, call
``ProductService``, return a schema. No SQL, no ``HTTPException`` for domain
cases — typed domain exceptions bubble to the handler registered in ``main.py``.
The two body/response conversions per category live in ``_to_input`` and
``_to_response``; every other route is category-agnostic.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional, Union
from uuid import UUID

from fastapi import APIRouter, Body, Depends, File, Query, Response, UploadFile, status

from backend.libs.auth.permissions import UserRole, get_current_user, require_role
from backend.libs.common.exceptions import ValidationException
from backend.services.products.src.api.ecommerce import router as ecommerce_router
from backend.services.products.src.api.schemas.batteries import (
    BatteryCreate,
    BatteryDetails as BatteryDetailsSchema,
    BatteryResponse,
)
from backend.services.products.src.api.schemas.brands import (
    ProductBrandCreate,
    ProductBrandResponse,
    ProductBrandUpdate,
)
from backend.services.products.src.api.schemas.images import ProductImageUploadResponse
from backend.services.products.src.api.schemas.inverters import (
    InverterCreate,
    InverterDetails as InverterDetailsSchema,
    InverterResponse,
)
from backend.services.products.src.api.schemas.packages import (
    PackageCreate,
    PackageDetails as PackageDetailsSchema,
    PackageResponse,
)
from backend.services.products.src.api.schemas.panels import (
    PanelCreate,
    PanelDetails as PanelDetailsSchema,
    PanelResponse,
)
from backend.services.products.src.api.schemas.product import (
    ProductCreate,
    ProductPageResponse,
    ProductResponse,
    ProductUpdate,
)
from backend.services.products.src.api.schemas.services import (
    ServiceCreate,
    ServiceDetails as ServiceDetailsSchema,
    ServiceResponse,
)
from backend.services.products.src.domain.constants import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    ProductCategory,
    ProductStatus,
)
from backend.services.products.src.domain.models import (
    BatteryDetails as BatteryDetailsModel,
    ImageUploadFile,
    InverterDetails as InverterDetailsModel,
    PackageDetails as PackageDetailsModel,
    PanelDetails as PanelDetailsModel,
    Product,
    ProductAggregate,
    ProductBrand,
    ProductBrandPatch,
    ProductInput,
    ProductQuery,
    ServiceDetails as ServiceDetailsModel,
)
from backend.services.products.src.services.brand_service import get_brand_service
from backend.services.products.src.services.product_service import get_product_service

router = APIRouter(
    prefix="/api/v1/products",
    tags=["Products"],
    redirect_slashes=False,
)

# The shop catalogue lives in its own tables under ``/api/v1/ecommerce`` — a
# prefix ``include_router`` cannot build, because it always stacks this
# router's ``/api/v1/products`` in front. Appending the routes instead mounts
# them at the paths they were declared with, and the gateway keeps getting
# both surfaces from this one module.
router.routes.extend(ecommerce_router.routes)

# Catalogue writes are an admin action, plus the two manager roles: a sales or
# support manager keeps the catalogue their team quotes from up to date. Every
# signed-in user can browse.
_CATALOGUE_WRITE = require_role(
    UserRole.ADMIN,
    UserRole.SUPERADMIN,
    UserRole.SALES_MANAGER,
    UserRole.SUPPORT_MANAGER,
)

# Every category's create/update body. The route unions live in
# ``api/schemas/product.py``; each member converges on one ``ProductInput``.
_CreatePayload = Union[
    PanelCreate,
    InverterCreate,
    BatteryCreate,
    ServiceCreate,
    PackageCreate,
]


def _decimal(value: Optional[float]) -> Optional[Decimal]:
    """``float`` comes off the wire; ``Decimal`` goes into psycopg's numeric."""
    return None if value is None else Decimal(str(value))


def _plain_float(value: Optional[Decimal]) -> Optional[float]:
    return None if value is None else float(value)


def _to_domain_inverter(details: InverterDetailsSchema) -> InverterDetailsModel:
    """Map the inverter request block onto the frozen domain block."""
    return InverterDetailsModel(
        rated_output_power=_decimal(details.rated_output_power),
        inverter_type=details.inverter_type.value,
        phase_type=details.phase_type.value,
        max_pv_input_power=_decimal(details.max_pv_input_power),
        max_pv_input_voltage=_decimal(details.max_pv_input_voltage),
        mppt_voltage_min=_decimal(details.mppt_voltage_min),
        mppt_voltage_max=_decimal(details.mppt_voltage_max),
        mppt_count=details.mppt_count,
        max_pv_input_current=_decimal(details.max_pv_input_current),
        battery_compatible=details.battery_compatible,
        parallel_capable=details.parallel_capable,
        battery_chemistries=(
            tuple(chemistry.value for chemistry in details.battery_chemistries)
            if details.battery_chemistries is not None
            else None
        ),
        battery_voltage_min=_decimal(details.battery_voltage_min),
        battery_voltage_max=_decimal(details.battery_voltage_max),
        max_charging_power=_decimal(details.max_charging_power),
        max_discharging_power=_decimal(details.max_discharging_power),
        peak_efficiency=_decimal(details.peak_efficiency),
        ip_rating=details.ip_rating.value if details.ip_rating is not None else None,
        warranty_years=details.warranty_years,
        manufacturing_country=details.manufacturing_country,
        datasheet_url=details.datasheet_url,
    )


def _to_domain_panel(payload: PanelCreate) -> PanelDetailsModel:
    """Map the panel body onto the frozen domain block.

    The rated power is a main-form field and therefore sits at the top of the
    body, while everything else is behind the optional "Additional info"
    section and may be absent entirely.
    """
    details = payload.panel

    if details is None:
        return PanelDetailsModel(rated_power=payload.rated_power)

    return PanelDetailsModel(
        rated_power=payload.rated_power,
        cell_technology=details.cell_technology,
        panel_type=details.panel_type.value if details.panel_type is not None else None,
        efficiency=_decimal(details.efficiency),
        dimensions=details.dimensions,
        weight=_decimal(details.weight),
        manufacturing_country=details.manufacturing_country,
        voc=_decimal(details.voc),
        vmp=_decimal(details.vmp),
        isc=_decimal(details.isc),
        imp=_decimal(details.imp),
        warranty=details.warranty,
        image_url=details.image_url,
        datasheet_url=details.datasheet_url,
    )


def _to_domain_battery(details: BatteryDetailsSchema) -> BatteryDetailsModel:
    """Map the battery request block onto the frozen domain block.

    The battery drawer nests its three main-form fields with the storage block
    instead of lifting one to the top of the body, so they arrive here.
    """
    return BatteryDetailsModel(
        chemistry=details.chemistry.value,
        nominal_capacity=Decimal(str(details.nominal_capacity)),
        nominal_voltage=Decimal(str(details.nominal_voltage)),
        usable_capacity=_decimal(details.usable_capacity),
        depth_of_discharge=_decimal(details.depth_of_discharge),
        max_charging_current=_decimal(details.max_charging_current),
        max_discharging_current=_decimal(details.max_discharging_current),
        max_charging_power=_decimal(details.max_charging_power),
        max_discharging_power=_decimal(details.max_discharging_power),
        cycle_life=details.cycle_life,
        round_trip_efficiency=_decimal(details.round_trip_efficiency),
        battery_type=(
            details.battery_type.value if details.battery_type is not None else None
        ),
        expandable=details.expandable,
        max_expandable_units=details.max_expandable_units,
        warranty_years=details.warranty_years,
        operating_temperature_min=_decimal(details.operating_temperature_min),
        operating_temperature_max=_decimal(details.operating_temperature_max),
        compatible_inverter_models=(
            tuple(details.compatible_inverter_models)
            if details.compatible_inverter_models is not None
            else None
        ),
        communication_protocols=(
            tuple(protocol.value for protocol in details.communication_protocols)
            if details.communication_protocols is not None
            else None
        ),
        manufacturing_country=details.manufacturing_country,
        images=tuple(details.images) if details.images is not None else None,
        datasheet_url=details.datasheet_url,
    )


def _to_domain_service(payload: ServiceCreate) -> ServiceDetailsModel:
    """Map the service body onto the frozen domain block.

    The three main-form selectors sit at the top of the body while the scope
    fields nest under ``service``, unlike the other tabs. ``description`` is not
    part of the block: the database keeps it on ``products``.
    """
    details = payload.service

    return ServiceDetailsModel(
        service_category=payload.service_category.value,
        service_subcategory=payload.service_subcategory.value,
        pricing_type=payload.pricing_type.value,
        customer_types=(
            tuple(customer_type.value for customer_type in details.customer_types)
            if details.customer_types is not None
            else None
        ),
        system_types=(
            tuple(system_type.value for system_type in details.system_types)
            if details.system_types is not None
            else None
        ),
        min_system_capacity=_decimal(details.min_system_capacity),
        max_system_capacity=_decimal(details.max_system_capacity),
        service_areas=(
            tuple(details.service_areas) if details.service_areas is not None else None
        ),
        estimated_duration=_decimal(details.estimated_duration),
        duration_unit=(
            details.duration_unit.value if details.duration_unit is not None else None
        ),
        warranty=_decimal(details.warranty),
        warranty_unit=(
            details.warranty_unit.value if details.warranty_unit is not None else None
        ),
        additional_terms=details.additional_terms,
        images=tuple(details.images) if details.images is not None else None,
    )


def _to_domain_package(payload: PackageCreate) -> PackageDetailsModel:
    """Map the package body onto the frozen domain block.

    The includes line sits at the top of the body while the image nests under
    ``package``; both are optional at the block level because a package always
    has its line but may have no image yet.
    """
    details = payload.package

    return PackageDetailsModel(
        spec=payload.spec,
        image_url=details.image_url if details is not None else None,
    )


def _to_domain_product(
    payload: _CreatePayload,
    description: Optional[str],
) -> Product:
    """The shared ``products`` columns of a create/update body.

    The stored ``spec`` line is rebuilt by the category handler from the
    structured fields, so whatever the form previewed is ignored here.
    """
    return Product(
        category=payload.category,
        name=payload.name,
        sku=payload.sku,
        brand=payload.brand,
        spec=payload.spec or "",
        unit_price=_decimal(payload.unit_price),
        buy_price=_decimal(payload.buy_price),
        stock=payload.stock,
        status=payload.status.value,
        description=description,
    )


def _to_input(payload: _CreatePayload) -> ProductInput:
    """Convert a create/update body into the domain input the service expects."""
    if isinstance(payload, PanelCreate):
        return ProductInput(
            product=_to_domain_product(
                payload,
                payload.panel.description if payload.panel is not None else None,
            ),
            panel=_to_domain_panel(payload),
        )

    if isinstance(payload, BatteryCreate):
        return ProductInput(
            product=_to_domain_product(payload, payload.battery.description),
            battery=_to_domain_battery(payload.battery),
        )

    if isinstance(payload, ServiceCreate):
        return ProductInput(
            product=_to_domain_product(payload, payload.service.description),
            service=_to_domain_service(payload),
        )

    if isinstance(payload, PackageCreate):
        # A package has no description field: its summary is the includes line.
        return ProductInput(
            product=_to_domain_product(payload, None),
            package=_to_domain_package(payload),
        )

    return ProductInput(
        product=_to_domain_product(payload, payload.inverter.description),
        inverter=_to_domain_inverter(payload.inverter),
    )


def _panel_block(
    details: PanelDetailsModel,
    description: Optional[str],
) -> Optional[PanelDetailsSchema]:
    """Rebuild the "Additional info" block, or ``None`` when nothing was captured."""
    block = PanelDetailsSchema(
        cell_technology=details.cell_technology,
        panel_type=details.panel_type,
        efficiency=_plain_float(details.efficiency),
        dimensions=details.dimensions,
        weight=_plain_float(details.weight),
        manufacturing_country=details.manufacturing_country,
        voc=_plain_float(details.voc),
        vmp=_plain_float(details.vmp),
        isc=_plain_float(details.isc),
        imp=_plain_float(details.imp),
        warranty=details.warranty,
        image_url=details.image_url,
        datasheet_url=details.datasheet_url,
        # ``description`` lives on ``products``, but the edit drawer reads it
        # from the category block, so it is re-attached here.
        description=description,
    )
    return block if block.model_dump(exclude_none=True) else None


def _inverter_response(aggregate: ProductAggregate) -> InverterResponse:
    """Convert a stored inverter aggregate into the row the table renders."""
    details = aggregate.inverter

    block = None
    if details is not None:
        block = InverterDetailsSchema(
            rated_output_power=float(details.rated_output_power),
            inverter_type=details.inverter_type,
            phase_type=details.phase_type,
            max_pv_input_power=_plain_float(details.max_pv_input_power),
            max_pv_input_voltage=_plain_float(details.max_pv_input_voltage),
            mppt_voltage_min=_plain_float(details.mppt_voltage_min),
            mppt_voltage_max=_plain_float(details.mppt_voltage_max),
            mppt_count=details.mppt_count,
            max_pv_input_current=_plain_float(details.max_pv_input_current),
            battery_compatible=details.battery_compatible,
            parallel_capable=details.parallel_capable,
            battery_chemistries=(
                list(details.battery_chemistries)
                if details.battery_chemistries is not None
                else None
            ),
            battery_voltage_min=_plain_float(details.battery_voltage_min),
            battery_voltage_max=_plain_float(details.battery_voltage_max),
            max_charging_power=_plain_float(details.max_charging_power),
            max_discharging_power=_plain_float(details.max_discharging_power),
            peak_efficiency=_plain_float(details.peak_efficiency),
            ip_rating=details.ip_rating,
            warranty_years=details.warranty_years,
            manufacturing_country=details.manufacturing_country,
            description=aggregate.product.description,
            datasheet_url=details.datasheet_url,
        )

    return InverterResponse(
        id=aggregate.id,
        category="inverters",
        name=aggregate.product.name,
        sku=aggregate.product.sku,
        brand=aggregate.product.brand,
        spec=aggregate.product.spec,
        unit_price=float(aggregate.product.unit_price),
        buy_price=_plain_float(aggregate.product.buy_price),
        stock=aggregate.product.stock,
        status=aggregate.product.status,
        updated_at=aggregate.updated_at,
        inverter=block,
    )


def _panel_response(aggregate: ProductAggregate) -> PanelResponse:
    """Convert a stored panel aggregate into the row the table renders."""
    details = aggregate.panel

    return PanelResponse(
        id=aggregate.id,
        category="panels",
        name=aggregate.product.name,
        sku=aggregate.product.sku,
        brand=aggregate.product.brand,
        spec=aggregate.product.spec,
        unit_price=float(aggregate.product.unit_price),
        buy_price=_plain_float(aggregate.product.buy_price),
        stock=aggregate.product.stock,
        status=aggregate.product.status,
        updated_at=aggregate.updated_at,
        # A stored panel always has a rated power on its base row, so this is
        # only absent when the panels handler is not registered.
        rated_power=details.rated_power if details is not None else None,
        panel=(
            _panel_block(details, aggregate.product.description)
            if details is not None
            else None
        ),
    )


def _battery_response(aggregate: ProductAggregate) -> BatteryResponse:
    """Convert a stored battery aggregate into the row the table renders."""
    details = aggregate.battery

    block = None
    if details is not None:
        block = BatteryDetailsSchema(
            chemistry=details.chemistry,
            nominal_capacity=float(details.nominal_capacity),
            nominal_voltage=float(details.nominal_voltage),
            usable_capacity=_plain_float(details.usable_capacity),
            depth_of_discharge=_plain_float(details.depth_of_discharge),
            max_charging_current=_plain_float(details.max_charging_current),
            max_discharging_current=_plain_float(details.max_discharging_current),
            max_charging_power=_plain_float(details.max_charging_power),
            max_discharging_power=_plain_float(details.max_discharging_power),
            cycle_life=details.cycle_life,
            round_trip_efficiency=_plain_float(details.round_trip_efficiency),
            battery_type=details.battery_type,
            expandable=details.expandable,
            max_expandable_units=details.max_expandable_units,
            warranty_years=details.warranty_years,
            operating_temperature_min=_plain_float(details.operating_temperature_min),
            operating_temperature_max=_plain_float(details.operating_temperature_max),
            compatible_inverter_models=(
                list(details.compatible_inverter_models)
                if details.compatible_inverter_models is not None
                else None
            ),
            communication_protocols=(
                list(details.communication_protocols)
                if details.communication_protocols is not None
                else None
            ),
            manufacturing_country=details.manufacturing_country,
            images=list(details.images) if details.images is not None else None,
            datasheet_url=details.datasheet_url,
            # ``description`` lives on ``products``, but the edit drawer reads
            # it from the category block, so it is re-attached here.
            description=aggregate.product.description,
        )

    return BatteryResponse(
        id=aggregate.id,
        category="batteries",
        name=aggregate.product.name,
        sku=aggregate.product.sku,
        brand=aggregate.product.brand,
        spec=aggregate.product.spec,
        unit_price=float(aggregate.product.unit_price),
        buy_price=_plain_float(aggregate.product.buy_price),
        stock=aggregate.product.stock,
        status=aggregate.product.status,
        updated_at=aggregate.updated_at,
        battery=block,
    )


def _service_response(aggregate: ProductAggregate) -> ServiceResponse:
    """Convert a stored service aggregate into the row the table renders."""
    details = aggregate.service

    block = None
    if details is not None:
        block = ServiceDetailsSchema(
            # ``description`` lives on ``products``, but the edit drawer reads
            # it from the category block, so it is re-attached here. The
            # category-conditional CHECK keeps it non-blank for a service.
            description=aggregate.product.description,
            customer_types=(
                list(details.customer_types) if details.customer_types is not None else None
            ),
            system_types=(
                list(details.system_types) if details.system_types is not None else None
            ),
            min_system_capacity=_plain_float(details.min_system_capacity),
            max_system_capacity=_plain_float(details.max_system_capacity),
            service_areas=(
                list(details.service_areas) if details.service_areas is not None else None
            ),
            estimated_duration=_plain_float(details.estimated_duration),
            duration_unit=details.duration_unit,
            warranty=_plain_float(details.warranty),
            warranty_unit=details.warranty_unit,
            images=list(details.images) if details.images is not None else None,
            additional_terms=details.additional_terms,
        )

    return ServiceResponse(
        id=aggregate.id,
        category="services",
        name=aggregate.product.name,
        sku=aggregate.product.sku,
        brand=aggregate.product.brand,
        spec=aggregate.product.spec,
        unit_price=float(aggregate.product.unit_price),
        buy_price=_plain_float(aggregate.product.buy_price),
        stock=aggregate.product.stock,
        status=aggregate.product.status,
        updated_at=aggregate.updated_at,
        service_category=details.service_category if details is not None else None,
        service_subcategory=details.service_subcategory if details is not None else None,
        pricing_type=details.pricing_type if details is not None else None,
        service=block,
    )


def _package_response(aggregate: ProductAggregate) -> PackageResponse:
    """Convert a stored package aggregate into the row the table renders."""
    details = aggregate.package
    image_url = details.image_url if details is not None else None

    return PackageResponse(
        id=aggregate.id,
        category="packages",
        name=aggregate.product.name,
        sku=aggregate.product.sku,
        brand=aggregate.product.brand,
        spec=aggregate.product.spec,
        unit_price=float(aggregate.product.unit_price),
        buy_price=_plain_float(aggregate.product.buy_price),
        stock=aggregate.product.stock,
        status=aggregate.product.status,
        updated_at=aggregate.updated_at,
        # The block only exists when an image was captured; the drawer binds the
        # path to the picker either way.
        package=PackageDetailsSchema(image_url=image_url) if image_url else None,
    )


def _to_response(
    aggregate: ProductAggregate,
) -> Union[
    PanelResponse,
    InverterResponse,
    BatteryResponse,
    ServiceResponse,
    PackageResponse,
]:
    """Convert a stored aggregate back into the row the table renders."""
    if aggregate.product.category == ProductCategory.PANELS.value:
        return _panel_response(aggregate)

    if aggregate.product.category == ProductCategory.BATTERIES.value:
        return _battery_response(aggregate)

    if aggregate.product.category == ProductCategory.SERVICES.value:
        return _service_response(aggregate)

    if aggregate.product.category == ProductCategory.PACKAGES.value:
        return _package_response(aggregate)

    return _inverter_response(aggregate)


def _filter_value(value: Optional[str]) -> Optional[str]:
    """Treat the filter bar's "all" sentinel (and blanks) as "no filter"."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned or cleaned.lower() == "all":
        return None
    return cleaned


def _status_value(value: Optional[str]) -> Optional[str]:
    cleaned = _filter_value(value)
    if cleaned is None:
        return None
    try:
        return ProductStatus(cleaned.lower()).value
    except ValueError:
        raise ValidationException(
            "Unknown product status",
            field="status",
            details={"status": value},
        ) from None


def _category_value(value: str) -> str:
    """Accept only the five catalogue tabs, so a typo cannot 400 deep in SQL."""
    try:
        return ProductCategory(value.strip().lower()).value
    except ValueError:
        raise ValidationException(
            "Unknown product category",
            field="category",
            details={"category": value},
        ) from None


def _brand_response(brand: ProductBrand) -> ProductBrandResponse:
    return ProductBrandResponse(
        id=brand.id,
        category=brand.category,
        name=brand.name,
        is_active=brand.is_active,
    )


@router.get(
    "",
    response_model=ProductPageResponse,
    summary="List one catalogue tab",
    description="Returns one page of the requested category, filtered and sorted.",
)
async def list_products(
    category: str = Query(
        ...,
        description="Catalogue tab: panels, inverters, batteries, services or packages",
    ),
    status_filter: Optional[str] = Query(
        None,
        alias="status",
        description="active, inactive, draft, paused or all",
    ),
    brand: Optional[str] = Query(None, description="Brand name, or all"),
    search: Optional[str] = Query(None, max_length=120, description="Name, SKU, brand or spec"),
    sort: str = Query("name", description="name, unitPrice or updatedAt"),
    order: str = Query("asc", description="asc or desc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    current_user: dict = Depends(get_current_user),
) -> ProductPageResponse:
    """Return one page of a category tab."""
    query = ProductQuery(
        tenant_id=current_user["tenant_id"],
        category=category.strip().lower(),
        status=_status_value(status_filter),
        brand=_filter_value(brand),
        search=_filter_value(search),
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
    )
    result = await get_product_service().list_products(query)

    return ProductPageResponse(
        items=[_to_response(item) for item in result.items],
        total=result.total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a product",
    description="Creates a product in the category named in the body. Requires the tenant admin role.",
)
async def create_product(
    payload: ProductCreate = Body(..., discriminator="category"),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_CATALOGUE_WRITE),
) -> ProductResponse:
    """Insert the product and its category block in one transaction."""
    aggregate = await get_product_service().create_product(
        current_user["tenant_id"],
        UUID(current_user["user_id"]),
        _to_input(payload),
    )
    return _to_response(aggregate)


@router.post(
    "/images",
    response_model=ProductImageUploadResponse,
    status_code=status.HTTP_200_OK,
    summary="Upload a product image",
    description=(
        "Stores one image for the authenticated tenant and returns the URL to put in "
        "the form. Requires the tenant admin role."
    ),
)
async def upload_product_image(
    file: UploadFile = File(..., description="Image (jpg, png, webp or gif; max 5 MB)"),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_CATALOGUE_WRITE),
) -> ProductImageUploadResponse:
    """Store one catalogue image and hand back its URL."""
    stored = await get_product_service().upload_image(
        current_user["tenant_id"],
        ImageUploadFile(
            filename=file.filename or "image.png",
            content_type=file.content_type,
            content=await file.read(),
        ),
    )
    return ProductImageUploadResponse(
        url=stored.display_url,
        storage_key=stored.storage_key,
    )


# --- the tenant's manufacturer list ------------------------------------------
# Declared before ``/{product_id}`` so a literal path never reaches the UUID
# converter.


@router.get(
    "/brands",
    response_model=list[ProductBrandResponse],
    summary="List one tab's manufacturers",
    description=(
        "Returns the manufacturer/brand names the authenticated tenant keeps for "
        "the requested tab, alphabetical. Readable by every signed-in role because "
        "the product forms need it."
    ),
)
async def list_product_brands(
    category: str = Query(
        ...,
        description="Catalogue tab: panels, inverters, batteries, services or packages",
    ),
    include_inactive: bool = Query(
        False,
        description="Include names the tenant has hidden from the forms",
    ),
    current_user: dict = Depends(get_current_user),
) -> list[ProductBrandResponse]:
    """Return the tenant's brand names for one catalogue tab."""
    brands = await get_brand_service().list_brands(
        current_user["tenant_id"],
        _category_value(category),
        include_inactive=include_inactive,
    )
    return [_brand_response(brand) for brand in brands]


@router.post(
    "/brands",
    response_model=ProductBrandResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a manufacturer",
    description="Adds one brand name to a tab. Requires the tenant admin role.",
)
async def create_product_brand(
    payload: ProductBrandCreate,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_CATALOGUE_WRITE),
) -> ProductBrandResponse:
    """Add one brand name to the tenant's list for a tab."""
    brand = await get_brand_service().create_brand(
        current_user["tenant_id"],
        UUID(current_user["user_id"]),
        payload.category.value,
        payload.name,
    )
    return _brand_response(brand)


@router.patch(
    "/brands/{brand_id}",
    response_model=ProductBrandResponse,
    summary="Rename or hide a manufacturer",
    description=(
        "Renames a brand, or hides it from the pickers without deleting it. "
        "Requires the tenant admin role."
    ),
)
async def update_product_brand(
    brand_id: UUID,
    payload: ProductBrandUpdate,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_CATALOGUE_WRITE),
) -> ProductBrandResponse:
    """Patch one brand name or its visibility."""
    brand = await get_brand_service().update_brand(
        current_user["tenant_id"],
        UUID(current_user["user_id"]),
        brand_id,
        ProductBrandPatch(name=payload.name, is_active=payload.is_active),
    )
    return _brand_response(brand)


@router.delete(
    "/brands/{brand_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a manufacturer",
    description=(
        "Removes one brand from the pickers. Products keep the brand they were "
        "saved with. Requires the tenant admin role."
    ),
)
async def delete_product_brand(
    brand_id: UUID,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_CATALOGUE_WRITE),
) -> Response:
    """Remove one brand name from the tenant's list."""
    await get_brand_service().delete_brand(current_user["tenant_id"], brand_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Get one product",
    description="Returns a single product with its category block.",
)
async def get_product(
    product_id: UUID,
    current_user: dict = Depends(get_current_user),
) -> ProductResponse:
    """Return one product by id."""
    aggregate = await get_product_service().get_product(
        current_user["tenant_id"],
        product_id,
    )
    return _to_response(aggregate)


@router.put(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Update a product",
    description="Replaces the editable fields and the category block. Requires the tenant admin role.",
)
async def update_product(
    product_id: UUID,
    payload: ProductUpdate = Body(..., discriminator="category"),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_CATALOGUE_WRITE),
) -> ProductResponse:
    """Update one product."""
    aggregate = await get_product_service().update_product(
        current_user["tenant_id"],
        UUID(current_user["user_id"]),
        product_id,
        _to_input(payload),
    )
    return _to_response(aggregate)


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a product",
    description="Soft deletes the product so its SKU can be reused. Requires the tenant admin role.",
)
async def delete_product(
    product_id: UUID,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_CATALOGUE_WRITE),
) -> Response:
    """Soft delete one product."""
    await get_product_service().delete_product(
        current_user["tenant_id"],
        UUID(current_user["user_id"]),
        product_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)

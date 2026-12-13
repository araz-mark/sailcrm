"""HTTP routes for the tenant shop catalogue.

Public surface (all under ``/api/v1/ecommerce/products``)::

    GET    ""                    list, filtered by status/channel/stock
    POST   ""                    create a product with its variants
    POST   "/images"             upload one gallery image for the form
    GET    "/{product_id}"       one product with options, variants and stock
    PUT    "/{product_id}"       update, keeping the variant ids it echoes back
    DELETE "/{product_id}"       soft delete; the handle and SKUs are freed

The prefix is mounted alongside ``/api/v1/products`` by the products router, so
the gateway needs no extra mount. Shop products are *not* a ``products``
category: a shop product has no single SKU, price or stock number, it has a
variant matrix, and it lives in the ``ecommerce_*`` tables.

Handlers stay thin: resolve ``tenant_id`` / ``user_id`` from
``get_current_user``, convert Pydantic into domain objects, call
``EcommerceService``, return a schema. No SQL, no ``HTTPException`` for domain
cases — typed domain exceptions bubble to the handler registered in ``main.py``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status

from backend.libs.auth.permissions import UserRole, get_current_user, require_role
from backend.libs.common.exceptions import ValidationException
from backend.services.products.src.api.schemas.ecommerce import (
    EcommerceOptionSchema,
    EcommerceProductPageResponse,
    EcommerceProductPayload,
    EcommerceProductResponse,
    EcommerceVariantResponse,
)
from backend.services.products.src.api.schemas.images import ProductImageUploadResponse
from backend.services.products.src.domain.constants import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    EcommerceChannel,
    EcommerceStatus,
    InventoryState,
)
from backend.services.products.src.domain.models import (
    EcommerceOption,
    EcommerceProduct,
    EcommerceProductInput,
    EcommerceQuery,
    EcommerceVariantInput,
    ImageUploadFile,
)
from backend.services.products.src.services.ecommerce_service import (
    get_ecommerce_service,
)

router = APIRouter(
    prefix="/api/v1/ecommerce/products",
    tags=["Ecommerce"],
    redirect_slashes=False,
)

# Shop writes are an admin action, plus the two manager roles that also keep the
# solar catalogue; every signed-in user can browse the list.
_ECOMMERCE_WRITE = require_role(
    UserRole.ADMIN,
    UserRole.SUPERADMIN,
    UserRole.SALES_MANAGER,
    UserRole.SUPPORT_MANAGER,
)


def _decimal(value: Optional[float]) -> Optional[Decimal]:
    """``float`` comes off the wire; ``Decimal`` goes into psycopg's numeric."""
    return None if value is None else Decimal(str(value))


def _plain(value: Optional[Decimal]) -> Optional[float]:
    """``Decimal`` comes back from psycopg; the API answers in ``float``."""
    return None if value is None else float(value)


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
        return EcommerceStatus(cleaned.lower()).value
    except ValueError:
        raise ValidationException(
            "Unknown product status",
            field="status",
            details={"status": value},
        ) from None


def _channel_value(value: Optional[str]) -> Optional[str]:
    cleaned = _filter_value(value)
    if cleaned is None:
        return None
    try:
        return EcommerceChannel(cleaned.lower()).value
    except ValueError:
        raise ValidationException(
            "Unknown sales channel",
            field="channel",
            details={"channel": value},
        ) from None


def _stock_value(value: Optional[str]) -> Optional[str]:
    cleaned = _filter_value(value)
    if cleaned is None:
        return None
    try:
        return InventoryState(cleaned.lower()).value
    except ValueError:
        raise ValidationException(
            "Unknown stock filter",
            field="stock",
            details={"stock": value},
        ) from None


def _to_input(payload: EcommerceProductPayload) -> EcommerceProductInput:
    """Convert the drawer's body into the frozen domain object."""
    return EcommerceProductInput(
        title=payload.title,
        channel=payload.channel.value,
        status=payload.status.value,
        options=tuple(
            EcommerceOption(name=option.name, values=tuple(option.values))
            for option in payload.options
        ),
        variants=tuple(
            EcommerceVariantInput(
                id=variant.id,
                option_values=tuple(variant.option_values),
                sku=variant.sku,
                barcode=variant.barcode,
                buy_price=_decimal(variant.buy_price),
                unit_price=_decimal(variant.unit_price) or Decimal("0"),
                compare_at_price=_decimal(variant.compare_at_price),
                inventory_quantity=variant.inventory_quantity,
                inventory_policy=variant.inventory_policy.value,
                weight=_decimal(variant.weight),
            )
            for variant in payload.variants
        ),
        tags=tuple(payload.tags),
        images=tuple(payload.images),
        handle=payload.handle,
        description=payload.description,
        vendor=payload.vendor,
        product_type=payload.product_type,
        collection=payload.collection,
        track_inventory=payload.track_inventory,
        low_stock_threshold=payload.low_stock_threshold,
        requires_shipping=payload.requires_shipping,
        weight_unit=payload.weight_unit.value,
    )


def _to_response(product: EcommerceProduct) -> EcommerceProductResponse:
    """Convert a stored product back into the row the table renders."""
    return EcommerceProductResponse(
        id=product.id,
        title=product.title,
        handle=product.handle,
        description=product.description,
        vendor=product.vendor,
        product_type=product.product_type,
        collection=product.collection,
        tags=list(product.tags),
        channel=product.channel,
        status=product.status,
        options=[
            EcommerceOptionSchema(name=option.name, values=list(option.values))
            for option in product.options
        ],
        variants=[
            EcommerceVariantResponse(
                id=variant.id,
                option_values=list(variant.option_values),
                sku=variant.sku,
                barcode=variant.barcode,
                buy_price=_plain(variant.buy_price),
                unit_price=float(variant.unit_price),
                compare_at_price=_plain(variant.compare_at_price),
                inventory_quantity=variant.inventory_quantity,
                inventory_policy=variant.inventory_policy,
                weight=_plain(variant.weight),
            )
            for variant in product.variants
        ],
        images=list(product.images),
        track_inventory=product.track_inventory,
        low_stock_threshold=product.low_stock_threshold,
        requires_shipping=product.requires_shipping,
        weight_unit=product.weight_unit,
        updated_at=product.updated_at,
    )


@router.get(
    "",
    response_model=EcommerceProductPageResponse,
    summary="List the shop catalogue",
    description=(
        "Returns one page of the tenant's shop products, filtered by status, "
        "channel and derived stock state."
    ),
)
async def list_ecommerce_products(
    status_filter: Optional[str] = Query(
        None, alias="status", description="active, draft, archived or all"
    ),
    channel: Optional[str] = Query(
        None, description="shopify, woocommerce, custom or all"
    ),
    stock: Optional[str] = Query(
        None, description="in, low, out or all (derived from variant stock)"
    ),
    search: Optional[str] = Query(
        None, max_length=120, description="Title, vendor, type, handle, tag, SKU or barcode"
    ),
    sort: str = Query("title", description="title, price, inventory or updatedAt"),
    order: str = Query("asc", description="asc or desc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    current_user: dict = Depends(get_current_user),
) -> EcommerceProductPageResponse:
    """Return one page of shop products."""
    query = EcommerceQuery(
        tenant_id=current_user["tenant_id"],
        status=_status_value(status_filter),
        channel=_channel_value(channel),
        stock=_stock_value(stock),
        search=_filter_value(search),
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
    )
    result = await get_ecommerce_service().list_products(query)

    return EcommerceProductPageResponse(
        items=[_to_response(item) for item in result.items],
        total=result.total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=EcommerceProductResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a shop product",
    description=(
        "Creates a product with its option axes, one variant per combination "
        "and the starting stock. Requires the tenant admin role."
    ),
)
async def create_ecommerce_product(
    payload: EcommerceProductPayload,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_ECOMMERCE_WRITE),
) -> EcommerceProductResponse:
    """Insert the product and everything it owns in one transaction."""
    product = await get_ecommerce_service().create_product(
        current_user["tenant_id"],
        UUID(current_user["user_id"]),
        _to_input(payload),
    )
    return _to_response(product)


# Declared before ``/{product_id}`` so a literal path never reaches the UUID
# converter.
@router.post(
    "/images",
    response_model=ProductImageUploadResponse,
    status_code=status.HTTP_200_OK,
    summary="Upload a shop product image",
    description=(
        "Stores one gallery image for the authenticated tenant and returns the "
        "URL to put in the form. Requires the tenant admin role."
    ),
)
async def upload_ecommerce_image(
    file: UploadFile = File(..., description="Image (jpg, png, webp or gif; max 5 MB)"),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_ECOMMERCE_WRITE),
) -> ProductImageUploadResponse:
    """Store one gallery image and hand back its URL."""
    stored = await get_ecommerce_service().upload_image(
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


@router.get(
    "/{product_id}",
    response_model=EcommerceProductResponse,
    summary="Get one shop product",
    description="Returns a single product with its options, variants and stock.",
)
async def get_ecommerce_product(
    product_id: UUID,
    current_user: dict = Depends(get_current_user),
) -> EcommerceProductResponse:
    """Return one shop product by id."""
    product = await get_ecommerce_service().get_product(
        current_user["tenant_id"],
        product_id,
    )
    return _to_response(product)


@router.put(
    "/{product_id}",
    response_model=EcommerceProductResponse,
    summary="Update a shop product",
    description=(
        "Replaces the editable fields, the option axes, the variants it echoes "
        "back and the gallery. Variants sent without an id are created; the "
        "ones left out are deleted. Requires the tenant admin role."
    ),
)
async def update_ecommerce_product(
    product_id: UUID,
    payload: EcommerceProductPayload,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_ECOMMERCE_WRITE),
) -> EcommerceProductResponse:
    """Update one shop product and reconcile its children."""
    product = await get_ecommerce_service().update_product(
        current_user["tenant_id"],
        UUID(current_user["user_id"]),
        product_id,
        _to_input(payload),
    )
    return _to_response(product)


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a shop product",
    description=(
        "Soft deletes the product and removes its variants and gallery, so its "
        "handle and SKUs can be reused. Requires the tenant admin role."
    ),
)
async def delete_ecommerce_product(
    product_id: UUID,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_ECOMMERCE_WRITE),
) -> Response:
    """Soft delete one shop product."""
    await get_ecommerce_service().delete_product(
        current_user["tenant_id"],
        UUID(current_user["user_id"]),
        product_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)

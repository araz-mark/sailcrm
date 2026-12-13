"""Orchestration for the tenant shop catalogue.

Everything a "shopify-style" product needs happens here, in one transaction:
the listing row, its option axes, the variant matrix, the gallery, and the
stock levels plus their ledger rows. Repositories own the SQL; this module
owns the order the statements run in and the rules the database only
half-enforces.

The service never imports ``fastapi`` or the API schemas — the routers
translate Pydantic into the frozen dataclasses in ``domain/models.py``.

Three decisions worth knowing:

* **Handles** are slugified here, never trusted from the wire. The table has a
  ``^[a-z0-9]+(-[a-z0-9]+)*$`` CHECK, and a 400 from Postgres would name a
  constraint instead of the field.
* **Variants are updated in place** when the drawer echoes their id back.
  Replacing them would orphan ``ecommerce_inventory_levels`` and break the
  ledger, so the ids are preserved and only the removed rows are dropped.
* **Stock is a delta, not an assignment.** The quantity on a level is changed
  by ``desired - current`` and every change appends a movement, which is what
  keeps the audit trail truthful.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from collections import defaultdict
from typing import Any, Iterable, Mapping, Optional, Sequence
from uuid import UUID

from psycopg import AsyncCursor

from backend.libs.common.exceptions import (
    BusinessLogicException,
    DatabaseException,
    ErrorCode,
    HUPlatformException,
    ValidationException,
)
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.products.src.adapters.media_storage import (
    get_product_image_storage,
)
from backend.services.products.src.domain.constants import (
    MAX_ECOMMERCE_VARIANTS,
    MAX_PRODUCT_OPTIONS,
)
from backend.services.products.src.domain.models import (
    EcommerceOption,
    EcommercePage,
    EcommerceProduct,
    EcommerceProductInput,
    EcommerceQuery,
    EcommerceVariant,
    EcommerceVariantInput,
    ImageUploadFile,
    StoredImage,
)
from backend.services.products.src.repositories import ecommerce_repository

logger = get_logger(__name__)

_MAX_HANDLE_LENGTH = 160
_SLUG_BASE_LENGTH = 150
_NON_SLUG = re.compile(r"[^a-z0-9]+")


def _slugify(value: str) -> str:
    """Lowercase, dash-separated, accent-free; mirrors ``slugify`` in the form."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    slug = _NON_SLUG.sub("-", ascii_only.lower()).strip("-")
    return slug[:_SLUG_BASE_LENGTH].strip("-")


def _not_found(product_id: UUID | str) -> BusinessLogicException:
    return BusinessLogicException(
        "Product not found",
        error_code=ErrorCode.RESOURCE_NOT_FOUND,
        details={"product_id": str(product_id)},
    )


class EcommerceService:
    """Read and write the tenant's shop catalogue."""

    # --- reads ---------------------------------------------------------

    async def list_products(self, query: EcommerceQuery) -> EcommercePage:
        """Return one page of shop products plus the filtered total."""
        async with get_db_connection(query.tenant_id) as conn:
            async with conn.cursor() as cur:
                rows, total = await ecommerce_repository.list_page(cur, query)
                bundles = await self._load_bundles(
                    cur, query.tenant_id, [row["id"] for row in rows]
                )

        # Signing happens after the connection closes so storage latency never
        # holds a database session open.
        signed = await self._sign_groups(
            query.tenant_id,
            {row["id"]: bundle["images"] for row, bundle in zip(rows, bundles)},
        )

        items = tuple(
            self._to_domain(row, bundle, signed.get(row["id"], ()))
            for row, bundle in zip(rows, bundles)
        )
        return EcommercePage(items=items, total=total)

    async def get_product(self, tenant_id: str, product_id: UUID | str) -> EcommerceProduct:
        """Return one shop product, or raise not-found."""
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                row = await ecommerce_repository.get_product(cur, tenant_id, product_id)
                if row is None:
                    raise _not_found(product_id)
                bundle = (await self._load_bundles(cur, tenant_id, [row["id"]]))[0]

        signed = await self._sign_groups(tenant_id, {row["id"]: bundle["images"]})
        return self._to_domain(row, bundle, signed.get(row["id"], ()))

    # --- writes --------------------------------------------------------

    async def create_product(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        payload: EcommerceProductInput,
    ) -> EcommerceProduct:
        """Insert the listing, its axes, its variants, stock and gallery at once."""
        self._validate(payload)
        # Normalised before the transaction opens: a malformed or foreign image
        # value should fail before any row is written.
        images = self._stored_images(tenant_id, payload.images)

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    handle = await self._unique_handle(
                        cur, tenant_id, payload.title, payload.handle
                    )
                    row = await ecommerce_repository.insert_product(
                        cur,
                        {
                            **self._listing_values(payload, actor_id),
                            "tenant_id": tenant_id,
                            "handle": handle,
                            "created_by": actor_id,
                        },
                    )

                    option_ids = await self._write_options(cur, tenant_id, row["id"], payload)
                    location_id = None
                    if payload.track_inventory:
                        location_id = await ecommerce_repository.default_location_id(
                            cur, tenant_id
                        )

                    for position, variant in enumerate(payload.variants):
                        variant_id = await ecommerce_repository.insert_variant(
                            cur,
                            {
                                "tenant_id": tenant_id,
                                "product_id": row["id"],
                                "position": position,
                                **self._variant_values(variant),
                            },
                        )
                        await self._write_mappings(
                            cur, tenant_id, variant_id, variant, option_ids
                        )
                        if location_id is not None and variant.inventory_quantity:
                            await self._apply_stock(
                                cur,
                                tenant_id,
                                actor_id,
                                variant_id,
                                location_id,
                                variant.inventory_quantity,
                            )

                    await ecommerce_repository.replace_media(
                        cur, tenant_id, row["id"], images
                    )
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped to a 500 body
            logger.exception("Unexpected error creating a shop product")
            raise DatabaseException("Creating the product failed") from exc

        return await self.get_product(tenant_id, row["id"])

    async def update_product(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        product_id: UUID | str,
        payload: EcommerceProductInput,
    ) -> EcommerceProduct:
        """Patch the listing and reconcile axes, variants, stock and gallery."""
        self._validate(payload)
        images = self._stored_images(tenant_id, payload.images)
        previous_images: tuple[str, ...] = ()

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    existing = await ecommerce_repository.get_product(
                        cur, tenant_id, product_id
                    )
                    if existing is None:
                        raise _not_found(product_id)

                    previous_images = tuple(
                        row["url"]
                        for row in await ecommerce_repository.load_media(
                            cur, tenant_id, [product_id]
                        )
                    )

                    handle = await self._unique_handle(
                        cur, tenant_id, payload.title, payload.handle, exclude_id=product_id
                    )
                    row = await ecommerce_repository.update_product(
                        cur,
                        tenant_id,
                        product_id,
                        {
                            **self._listing_values(payload, actor_id),
                            "handle": handle,
                        },
                    )
                    if row is None:
                        raise _not_found(product_id)

                    option_ids = await self._write_options(
                        cur, tenant_id, product_id, payload
                    )
                    location_id = None
                    if payload.track_inventory:
                        location_id = await ecommerce_repository.default_location_id(
                            cur, tenant_id
                        )
                    await self._reconcile_variants(
                        cur,
                        tenant_id,
                        actor_id,
                        product_id,
                        payload,
                        option_ids,
                        location_id,
                    )

                    await ecommerce_repository.replace_media(
                        cur, tenant_id, product_id, images
                    )
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped to a 500 body
            logger.exception("Unexpected error updating shop product %s", product_id)
            raise DatabaseException("Updating the product failed") from exc

        for stale in previous_images:
            if stale not in images:
                await get_product_image_storage().delete_image(stale)

        return await self.get_product(tenant_id, product_id)

    async def delete_product(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        product_id: UUID | str,
    ) -> None:
        """Soft delete the listing and drop the rows that hold its SKUs."""
        images: tuple[str, ...] = ()
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    images = tuple(
                        row["url"]
                        for row in await ecommerce_repository.load_media(
                            cur, tenant_id, [product_id]
                        )
                    )
                    deleted = await ecommerce_repository.soft_delete_product(
                        cur, tenant_id, product_id, actor_id
                    )
                    if deleted is None:
                        raise _not_found(product_id)
                    await ecommerce_repository.delete_product_children(
                        cur, tenant_id, product_id
                    )
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - mapped to a 500 body
            logger.exception("Unexpected error deleting shop product %s", product_id)
            raise DatabaseException("Deleting the product failed") from exc

        for stored in images:
            await get_product_image_storage().delete_image(stored)

    async def upload_image(
        self,
        tenant_id: str,
        upload: ImageUploadFile,
    ) -> StoredImage:
        """Store one gallery image; the drawer uploads before the product exists."""
        return await get_product_image_storage().upload_image(
            tenant_id=tenant_id,
            upload=upload,
        )

    # --- validation ----------------------------------------------------

    @staticmethod
    def _validate(payload: EcommerceProductInput) -> None:
        """Reject what the CHECK constraints would reject, but name the field.

        The database still enforces every rule here; this pass exists so the
        drawer can highlight the offending input instead of showing a 400 that
        quotes a constraint name.
        """
        if len(payload.options) > MAX_PRODUCT_OPTIONS:
            raise ValidationException(
                f"A product can have at most {MAX_PRODUCT_OPTIONS} options",
                field="options",
            )

        axes: list[set[str]] = []
        seen_names: set[str] = set()
        for option in payload.options:
            name = option.name.strip()
            if not name:
                raise ValidationException("An option needs a name", field="options")
            if name.lower() in seen_names:
                raise ValidationException(
                    f"The option {name!r} is used twice",
                    field="options",
                    details={"option": name},
                )
            seen_names.add(name.lower())

            values = [value.strip() for value in option.values if value.strip()]
            if not values:
                raise ValidationException(
                    f"The option {name!r} needs at least one value",
                    field="options",
                    details={"option": name},
                )
            lowered = {value.lower() for value in values}
            if len(lowered) != len(values):
                raise ValidationException(
                    f"The option {name!r} repeats a value",
                    field="options",
                    details={"option": name},
                )
            axes.append(lowered)

        if len(payload.variants) > MAX_ECOMMERCE_VARIANTS:
            raise ValidationException(
                f"A product can have at most {MAX_ECOMMERCE_VARIANTS} variants",
                field="variants",
            )

        seen_skus: set[str] = set()
        seen_combinations: set[str] = set()
        for variant in payload.variants:
            sku = variant.sku.strip()
            if not sku:
                raise ValidationException("Every variant needs a SKU", field="variants")
            if sku.lower() in seen_skus:
                raise ValidationException(
                    "Two variants cannot share a SKU",
                    field="sku",
                    details={"sku": sku},
                )
            seen_skus.add(sku.lower())

            values = [value.strip() for value in variant.option_values]
            if len(values) != len(axes):
                raise ValidationException(
                    "Each variant must name one value per option",
                    field="variants",
                    details={"sku": sku, "expected": len(axes), "got": len(values)},
                )
            for index, value in enumerate(values):
                if value.lower() not in axes[index]:
                    raise ValidationException(
                        f"{value!r} is not a value of {payload.options[index].name!r}",
                        field="variants",
                        details={"sku": sku},
                    )

            combination = " / ".join(value.lower() for value in values)
            if combination in seen_combinations:
                raise ValidationException(
                    "Two variants cannot have the same combination of options",
                    field="variants",
                    details={"sku": sku},
                )
            seen_combinations.add(combination)

            compare_at = variant.compare_at_price
            if compare_at is not None and compare_at <= variant.unit_price:
                raise ValidationException(
                    "The compare-at price must be higher than the sell price",
                    field="compare_at_price",
                    details={"sku": sku},
                )

    # --- row mapping ---------------------------------------------------

    @staticmethod
    def _listing_values(
        payload: EcommerceProductInput,
        actor_id: Optional[UUID | str],
    ) -> dict[str, Any]:
        """The columns the drawer edits, without the derived ``handle``."""
        return {
            "title": payload.title.strip(),
            "description": payload.description,
            "vendor": payload.vendor,
            "product_type": payload.product_type,
            "collection": payload.collection,
            "tags": list(payload.tags),
            "channel": payload.channel,
            "status": payload.status,
            "track_inventory": payload.track_inventory,
            "low_stock_threshold": payload.low_stock_threshold,
            "requires_shipping": payload.requires_shipping,
            "weight_unit": payload.weight_unit,
            "updated_by": actor_id,
        }

    @staticmethod
    def _variant_values(variant: EcommerceVariantInput) -> dict[str, Any]:
        """The writable columns of one variant row."""
        return {
            "sku": variant.sku.strip(),
            "barcode": variant.barcode,
            "buy_price": variant.buy_price,
            "unit_price": variant.unit_price,
            "compare_at_price": variant.compare_at_price,
            "inventory_policy": variant.inventory_policy,
            "weight": variant.weight,
        }

    @staticmethod
    def _to_domain(
        row: Mapping[str, Any],
        bundle: Mapping[str, Any],
        images: Sequence[str],
    ) -> EcommerceProduct:
        """Rebuild one stored product from the row plus its child rows."""
        tracked = bool(row["track_inventory"])
        return EcommerceProduct(
            id=row["id"],
            title=row["title"],
            handle=row["handle"],
            channel=row["channel"],
            status=row["status"],
            options=bundle["options"],
            variants=bundle["variants"],
            images=tuple(images),
            tags=tuple(row["tags"] or ()),
            track_inventory=tracked,
            low_stock_threshold=int(row["low_stock_threshold"]),
            requires_shipping=bool(row["requires_shipping"]),
            weight_unit=row["weight_unit"],
            updated_at=row["updated_at"],
            description=row["description"],
            vendor=row["vendor"],
            product_type=row["product_type"],
            collection=row["collection"],
        )

    # --- child rows ----------------------------------------------------

    async def _load_bundles(
        self,
        cur: AsyncCursor,
        tenant_id: str,
        product_ids: Iterable[UUID | str],
    ) -> list[dict[str, Any]]:
        """Load the axes, variants and gallery of a page in four queries total.

        Returns one bundle per id, in the order given, so the caller can zip it
        with the listing rows it already has.
        """
        # psycopg hands back ``UUID`` objects, so both sides of every lookup are
        # stringified — otherwise a dict keyed by the driver's value never
        # matches the id the caller passed in.
        keys = [str(product_id) for product_id in product_ids]
        if not keys:
            return []

        option_rows = await ecommerce_repository.load_options(cur, tenant_id, keys)
        variant_rows = await ecommerce_repository.load_variants(cur, tenant_id, keys)
        mapping_rows = await ecommerce_repository.load_variant_option_values(
            cur, tenant_id, [row["id"] for row in variant_rows]
        )
        media_rows = await ecommerce_repository.load_media(cur, tenant_id, keys)

        options_by_product: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for row in option_rows:
            options_by_product[str(row["product_id"])].append(row)

        variants_by_product: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for row in variant_rows:
            variants_by_product[str(row["product_id"])].append(row)

        values_by_variant: dict[str, list[str]] = defaultdict(list)
        for row in mapping_rows:
            values_by_variant[str(row["variant_id"])].append(row["value"])

        images_by_product: dict[str, list[str]] = defaultdict(list)
        for row in media_rows:
            images_by_product[str(row["product_id"])].append(row["url"])

        bundles: list[dict[str, Any]] = []
        for key in keys:
            bundles.append(
                {
                    "options": self._options(options_by_product[key]),
                    "variants": self._variants(
                        variants_by_product[key], values_by_variant
                    ),
                    "images": tuple(images_by_product[key]),
                }
            )
        return bundles

    @staticmethod
    def _options(rows: Sequence[Mapping[str, Any]]) -> tuple[EcommerceOption, ...]:
        """Fold the flat option-value rows back into one object per axis."""
        if not rows:
            return ()

        names: dict[int, str] = {}
        values: dict[int, list[str]] = defaultdict(list)
        for row in rows:
            position = int(row["option_position"])
            names[position] = row["name"]
            values[position].append(row["value"])

        return tuple(
            EcommerceOption(name=names[position], values=tuple(values[position]))
            for position in sorted(values)
        )

    @staticmethod
    def _variants(
        rows: Sequence[Mapping[str, Any]],
        values_by_variant: Mapping[str, Sequence[str]],
    ) -> tuple[EcommerceVariant, ...]:
        """Rebuild the sellable rows, keeping the option order the axes define."""
        return tuple(
            EcommerceVariant(
                id=row["id"],
                option_values=tuple(values_by_variant.get(str(row["id"]), ())),
                sku=row["sku"],
                unit_price=row["unit_price"],
                inventory_quantity=int(row["inventory_quantity"]),
                inventory_policy=row["inventory_policy"],
                barcode=row["barcode"],
                buy_price=row["buy_price"],
                compare_at_price=row["compare_at_price"],
                weight=row["weight"],
            )
            for row in rows
        )

    async def _write_options(
        self,
        cur: AsyncCursor,
        tenant_id: str,
        product_id: UUID | str,
        payload: EcommerceProductInput,
    ) -> dict[tuple[int, str], tuple[UUID, UUID]]:
        """Replace the axes and return ``(axis, value) -> (option, value)`` ids."""
        await ecommerce_repository.delete_options(cur, tenant_id, product_id)

        resolved: dict[tuple[int, str], tuple[UUID, UUID]] = {}
        for position, option in enumerate(payload.options):
            option_id = await ecommerce_repository.insert_option(
                cur, tenant_id, product_id, position, option.name.strip()
            )
            for value_position, value in enumerate(option.values):
                option_value_id = await ecommerce_repository.insert_option_value(
                    cur, tenant_id, option_id, value_position, value.strip()
                )
                resolved[(position, value.strip().lower())] = (option_id, option_value_id)
        return resolved

    async def _write_mappings(
        self,
        cur: AsyncCursor,
        tenant_id: str,
        variant_id: UUID | str,
        variant: EcommerceVariantInput,
        option_ids: Mapping[tuple[int, str], tuple[UUID, UUID]],
    ) -> None:
        """Point one variant at one value of each axis."""
        for position, value in enumerate(variant.option_values):
            pair = option_ids.get((position, value.strip().lower()))
            if pair is None:
                # ``_validate`` already rejected this combination; reaching
                # here would mean the axes changed mid-request.
                raise ValidationException(
                    f"{value!r} is not a value of the product's options",
                    field="variants",
                    details={"sku": variant.sku},
                )
            await ecommerce_repository.insert_variant_option_value(
                cur, tenant_id, variant_id, pair[0], pair[1]
            )

    async def _reconcile_variants(
        self,
        cur: AsyncCursor,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        product_id: UUID | str,
        payload: EcommerceProductInput,
        option_ids: Mapping[tuple[int, str], tuple[UUID, UUID]],
        location_id: Optional[UUID],
    ) -> None:
        """Update, insert and delete variants so ids (and stock rows) survive."""
        existing_ids = {
            str(variant_id)
            for variant_id in await ecommerce_repository.load_variant_ids(
                cur, tenant_id, product_id
            )
        }

        keep: list[str] = []
        for variant in payload.variants:
            if variant.id is None:
                continue
            if str(variant.id) not in existing_ids:
                raise ValidationException(
                    "That variant does not belong to this product",
                    field="variants",
                    details={"variant_id": str(variant.id)},
                )
            keep.append(str(variant.id))

        # Positions are unique per product, so a variant moving from 1 to 0
        # would collide with the row still holding 0; offset first.
        await ecommerce_repository.delete_variants_except(
            cur, tenant_id, product_id, keep
        )
        if keep:
            await ecommerce_repository.shift_variant_positions(cur, tenant_id, product_id)

        for position, variant in enumerate(payload.variants):
            values = {"position": position, **self._variant_values(variant)}
            if variant.id is not None:
                variant_id = variant.id
                await ecommerce_repository.update_variant(
                    cur, tenant_id, variant_id, values
                )
            else:
                variant_id = await ecommerce_repository.insert_variant(
                    cur,
                    {
                        "tenant_id": tenant_id,
                        "product_id": product_id,
                        **values,
                    },
                )
            await self._write_mappings(cur, tenant_id, variant_id, variant, option_ids)

            if location_id is not None:
                await self._apply_stock(
                    cur,
                    tenant_id,
                    actor_id,
                    variant_id,
                    location_id,
                    variant.inventory_quantity,
                )

    # --- stock ---------------------------------------------------------

    @staticmethod
    async def _apply_stock(
        cur: AsyncCursor,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        variant_id: UUID | str,
        location_id: UUID,
        desired: int,
    ) -> None:
        """Move one variant towards ``desired`` and log the difference.

        Only the delta is written, so a level that already holds the right
        number produces no statement and no ledger row.
        """
        current = await ecommerce_repository.variant_quantity(
            cur, tenant_id, variant_id
        )
        delta = int(desired) - current
        if delta == 0:
            return

        level = await ecommerce_repository.location_level(
            cur, tenant_id, variant_id, location_id
        )
        new_level = level + delta
        if new_level < 0:
            # Stock sits at more than one location; lowering the total below
            # what the other locations hold cannot be expressed as one level.
            raise ValidationException(
                "This variant's stock is held at more than one location",
                field="variants",
                details={"variant_id": str(variant_id)},
            )

        await ecommerce_repository.set_level(
            cur, tenant_id, variant_id, location_id, new_level
        )
        await ecommerce_repository.insert_movement(
            cur, tenant_id, variant_id, location_id, delta, actor_id=actor_id
        )

    # --- media ---------------------------------------------------------

    @staticmethod
    def _stored_images(tenant_id: str, images: Sequence[str]) -> tuple[str, ...]:
        """Map the drawer's URLs onto the object keys the table keeps."""
        storage = get_product_image_storage()
        stored: list[str] = []
        for image in images:
            value = storage.stored_value(image, tenant_id=tenant_id, field="images")
            if value and value not in stored:
                stored.append(value)
        return tuple(stored)

    @staticmethod
    async def _sign_groups(
        tenant_id: str,
        groups: Mapping[UUID, Sequence[str]],
    ) -> dict[UUID, tuple[str, ...]]:
        """Sign a page of galleries in parallel, one gather for the whole page."""
        pairs = [
            (product_id, stored)
            for product_id, stored in groups.items()
            for stored in stored
        ]
        if not pairs:
            return {}

        urls = await asyncio.gather(
            *(
                get_product_image_storage().display_url(stored, tenant_id=tenant_id)
                for _product_id, stored in pairs
            )
        )

        signed: dict[UUID, list[str]] = defaultdict(list)
        for (product_id, _stored), url in zip(pairs, urls):
            if url:
                signed[product_id].append(url)
        return {product_id: tuple(urls) for product_id, urls in signed.items()}

    # --- handles -------------------------------------------------------

    @staticmethod
    async def _unique_handle(
        cur: AsyncCursor,
        tenant_id: str,
        title: str,
        requested: Optional[str],
        exclude_id: Optional[UUID | str] = None,
    ) -> str:
        """Slugify the requested handle and suffix it until it is free."""
        base = _slugify(requested or title) or "product"
        candidate = base
        suffix = 2
        while await ecommerce_repository.handle_in_use(
            cur, tenant_id, candidate, exclude_id
        ):
            candidate = f"{base}-{suffix}"[:_MAX_HANDLE_LENGTH].strip("-")
            suffix += 1
        return candidate


_ecommerce_service: Optional[EcommerceService] = None


def get_ecommerce_service() -> EcommerceService:
    """FastAPI dependency: one stateless service instance per process."""
    global _ecommerce_service
    if _ecommerce_service is None:
        _ecommerce_service = EcommerceService()
    return _ecommerce_service

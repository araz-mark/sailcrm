"""Package category handler.

``PackageHandler`` is the only handler without a detail table: a package is a
bundle of other catalogue rows, so everything the current form captures fits on
``products`` itself:

* the free-text "Includes" line is ``products.spec``, which
  ``ck_products_spec_not_blank`` requires anyway;
* the form's single image is stored as the cover row (position 0) of
  ``product_images``, the same joint the panel and service forms use.

Composition (``product_package_items``) is not written yet: the bundle editor
will fill it in through ``repositories/package_repository.py``, and
``describe_spec`` can then derive the line from the components instead of
storing what the form typed.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

from backend.libs.common.exceptions import ValidationException
from backend.services.products.src.domain.constants import ProductCategory
from backend.services.products.src.domain.models import PackageDetails


class PackageHandler:
    """Base-row behaviour for the packages tab."""

    category: str = ProductCategory.PACKAGES.value
    # No 1:1 detail table: everything the form captures lives on ``products``.
    detail_table: Optional[str] = None
    payload_field: str = "package"
    stores_cover_image: bool = True

    def validate(self, details: PackageDetails) -> None:
        """Re-check the invariants the CHECK constraints rely on.

        The Pydantic schema already rejects a blank line, but the service is
        also called from tests and future importers that bypass the API layer.
        """
        if not details.spec.strip():
            raise ValidationException(
                "The includes line must not be blank",
                field="spec",
            )

    def describe_spec(self, details: PackageDetails) -> str:
        """Keep the includes line as typed, e.g. ``12 panels · 5 kW inverter``.

        Every other tab rebuilds its spec from structured fields; a bundle has
        no such fields yet, so the stored line is the form's own text.
        """
        return details.spec.strip()

    def cover_image(self, details: PackageDetails) -> Optional[str]:
        """The form's single image URL, stored as the gallery's cover row."""
        return details.image_url

    def base_values(self, details: PackageDetails) -> dict[str, Any]:
        """No category-specific base columns: the includes line is ``spec``."""
        return {}

    def detail_values(self, details: PackageDetails) -> dict[str, Any]:
        """A package has no detail table, so there is nothing to upsert."""
        return {}

    def from_rows(
        self,
        base_row: Mapping[str, Any],
        detail_row: Optional[Mapping[str, Any]],
        cover_image: Optional[str] = None,
    ) -> PackageDetails:
        """Rebuild the block from the base row and its cover image."""
        return PackageDetails(spec=base_row["spec"], image_url=cover_image)

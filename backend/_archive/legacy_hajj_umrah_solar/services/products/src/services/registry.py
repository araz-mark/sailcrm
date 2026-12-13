"""Category handler registry.

Only categories registered here accept create/update requests; an unregistered
category answers ``OPERATION_NOT_ALLOWED`` instead of writing a base row no tab
can render.

Adding a category means: implement a handler with the same surface, add it to
``build_category_handlers()``, and give ``ProductInput`` / ``ProductAggregate``
the field its block maps to (named by ``payload_field``).
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Protocol

from backend.libs.common.exceptions import BusinessLogicException, ErrorCode
from backend.services.products.src.services.batteries import BatteryHandler
from backend.services.products.src.services.inverters import InverterHandler
from backend.services.products.src.services.offerings import ServiceHandler
from backend.services.products.src.services.packages import PackageHandler
from backend.services.products.src.services.panels import PanelHandler


class CategoryHandler(Protocol):
    """What the product service needs from one category."""

    category: str
    # The category's 1:1 detail table, or ``None`` when it has none (packages).
    detail_table: Optional[str]
    # Field on ``ProductInput`` / ``ProductAggregate`` that carries the block.
    payload_field: str
    # Whether the form's single image belongs in ``product_images`` position 0.
    stores_cover_image: bool

    def validate(self, details: Any) -> None: ...

    def describe_spec(self, details: Any) -> str: ...

    def base_values(self, details: Any) -> dict[str, Any]: ...

    def detail_values(self, details: Any) -> dict[str, Any]: ...

    def cover_image(self, details: Any) -> Optional[str]: ...

    def from_rows(
        self,
        base_row: Mapping[str, Any],
        detail_row: Optional[Mapping[str, Any]],
        cover_image: Optional[str] = None,
    ) -> Any: ...


def build_category_handlers() -> dict[str, CategoryHandler]:
    """Register the handlers that are implemented today."""
    handlers: list[CategoryHandler] = [
        PanelHandler(),
        InverterHandler(),
        BatteryHandler(),
        ServiceHandler(),
        PackageHandler(),
    ]
    return {handler.category: handler for handler in handlers}


_CATEGORY_HANDLERS: dict[str, CategoryHandler] = build_category_handlers()


def find_category_handler(category: str) -> Optional[CategoryHandler]:
    """Return the handler for ``category``, or ``None`` when not implemented."""
    return _CATEGORY_HANDLERS.get(category)


def get_category_handler(category: str) -> CategoryHandler:
    """Return the handler or fail with a 4xx-mapped domain exception."""
    handler = find_category_handler(category)
    if handler is None:
        raise BusinessLogicException(
            f"The {category} catalogue is not available yet",
            error_code=ErrorCode.OPERATION_NOT_ALLOWED,
            details={"category": category},
        )
    return handler


def supported_categories() -> tuple[str, ...]:
    """The categories the API can currently create and edit."""
    return tuple(sorted(_CATEGORY_HANDLERS))

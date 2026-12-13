"""The request/response types the product routes expose.

The collection URL is shared by every tab, so the body and the responses are
unions discriminated by ``category``: adding a category is one more member
here plus its handler in ``services/registry.py``, with no change to the route
signatures or to the frontend, which already posts ``{...input, category}``.
"""

from __future__ import annotations

from typing import Annotated, Union

from pydantic import BaseModel, Field

from backend.services.products.src.api.schemas.batteries import (
    BatteryCreate,
    BatteryResponse,
    BatteryUpdate,
)
from backend.services.products.src.api.schemas.inverters import (
    InverterCreate,
    InverterResponse,
    InverterUpdate,
)
from backend.services.products.src.api.schemas.packages import (
    PackageCreate,
    PackageResponse,
    PackageUpdate,
)
from backend.services.products.src.api.schemas.panels import (
    PanelCreate,
    PanelResponse,
    PanelUpdate,
)
from backend.services.products.src.api.schemas.services import (
    ServiceCreate,
    ServiceResponse,
    ServiceUpdate,
)

# Bind the discriminator at the route (``Body(..., discriminator="category")``)
# because FastAPI rejects ``Field(discriminator=...)`` in ``Annotated`` together
# with a body default.
ProductCreate = Union[
    PanelCreate,
    InverterCreate,
    BatteryCreate,
    ServiceCreate,
    PackageCreate,
]
ProductUpdate = Union[
    PanelUpdate,
    InverterUpdate,
    BatteryUpdate,
    ServiceUpdate,
    PackageUpdate,
]
ProductResponse = Annotated[
    Union[
        PanelResponse,
        InverterResponse,
        BatteryResponse,
        ServiceResponse,
        PackageResponse,
    ],
    Field(discriminator="category"),
]


class ProductPageResponse(BaseModel):
    """One page of catalogue rows, matching the frontend ``Paginated`` shape."""

    items: list[ProductResponse] = Field(..., description="Rows for the requested tab")
    total: int = Field(..., ge=0, description="Total rows matching the filters")
    page: int = Field(..., ge=1, description="Current page (1-based)")
    page_size: int = Field(..., ge=1, description="Rows per page")

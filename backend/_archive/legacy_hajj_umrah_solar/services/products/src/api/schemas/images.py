"""Catalogue image upload schemas.

The panel drawer uploads a file before it saves the product, so the stored URL
is known when the create/update body arrives. ``storage_key`` is what
``product_images.url`` keeps; ``url`` is what the browser renders.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ProductImageUploadResponse(BaseModel):
    """Result of uploading one catalogue image."""

    url: str = Field(
        ...,
        description=(
            "Browser-ready URL (signed when the image lives in a private bucket)"
        ),
    )
    storage_key: str = Field(
        ...,
        description="Object key persisted in product_images.url",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "url": "https://cdn.example.com/storage/v1/object/sign/aerosolar-media/"
                "uploads/products/acme/20261106_101500_9f3c1a2b.png?token=…",
                "storage_key": "uploads/products/acme/20261106_101500_9f3c1a2b.png",
            }
        }
    )

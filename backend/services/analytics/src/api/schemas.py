"""Responses for the public tracking routes.

Both endpoints are fire-and-forget: the browser uses ``sendBeacon`` and never
reads the body. The shapes exist so the OpenAPI document (and a manual
``curl``) still says exactly what happened.
"""

from pydantic import BaseModel, Field


class TrackingCollectResponse(BaseModel):
    """Acknowledgement of one batch.

    ``stored`` is false when the batch arrived without analytics consent; it is
    then counted and dropped rather than written.
    """

    received: bool = True
    stored: bool = True
    accepted: int = Field(0, description="Rows written for this batch")


class ConsentRecordResponse(BaseModel):
    """Acknowledgement of one consent decision."""

    received: bool = True
    recorded: bool = True

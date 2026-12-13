"""Pydantic I/O models for Facebook Leads (Make.com) integration."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class FacebookLeadsWebhookInfoResponse(BaseModel):
    """Tenant-specific Make.com webhook URL for Facebook Lead Ads."""

    model_config = ConfigDict(from_attributes=True)

    webhook_url: str = Field(
        ...,
        description="Public webhook URL to register in Make.com for this tenant",
    )


class FacebookLeadsWebhookAckResponse(BaseModel):
    """Acknowledgement returned to Make.com after processing a lead webhook."""

    model_config = ConfigDict(from_attributes=True)

    status: str = Field(default="ok", description="Processing status")
    lead_created: bool = Field(
        default=False,
        description="True when a CRM lead row was created from the payload",
    )
    lead_id: str | None = Field(
        default=None,
        description="Created lead UUID when lead_created is true",
    )
    note: str | None = Field(
        default=None,
        description="Optional detail when no lead was created",
    )

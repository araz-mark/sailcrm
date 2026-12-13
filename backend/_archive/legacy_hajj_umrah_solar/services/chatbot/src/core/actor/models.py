"""Actor identity passed through a conversation turn."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from backend.services.chatbot.src.domain.enums import ActorType, PricingContext


class ActorContext(BaseModel):
    """Who is speaking, and which pricing policy tools must receive."""

    model_config = ConfigDict(extra="forbid")

    actor_type: ActorType = Field(..., description="client, agent, or unknown")
    actor_id: str | None = Field(
        None, description="CRM actor id. Empty for a V1 client."
    )
    phone_number: str = Field(..., description="Customer phone number on the channel")
    tenant_id: str = Field(..., description="Tenant that owns the conversation")
    pricing_context: PricingContext = Field(
        ...,
        description="Rate policy passed to tools. V1 uses client.",
    )

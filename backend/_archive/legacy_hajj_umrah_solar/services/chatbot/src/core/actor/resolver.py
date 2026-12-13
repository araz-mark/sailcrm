"""Resolve the actor for an inbound phone number."""

from __future__ import annotations

from typing import Protocol

from backend.services.chatbot.src.core.actor.models import ActorContext
from backend.services.chatbot.src.domain.enums import ActorType, PricingContext


class ActorResolver(Protocol):
    """Lookup used by the conversation service. V2 can replace the implementation."""

    def resolve_actor(self, tenant_id: str, phone_number: str) -> ActorContext:
        """Return the actor for this tenant and phone."""


def resolve_actor(tenant_id: str, phone_number: str) -> ActorContext:
    """Return a B2C client. V1 does not look up agents."""
    return ActorContext(
        actor_type=ActorType.CLIENT,
        actor_id=None,
        phone_number=phone_number,
        tenant_id=tenant_id,
        pricing_context=PricingContext.CLIENT,
    )


class ClientActorResolver:
    """V1 resolver. Always returns a client pricing context."""

    def resolve_actor(self, tenant_id: str, phone_number: str) -> ActorContext:
        """Return the V1 client actor."""
        return resolve_actor(tenant_id, phone_number)

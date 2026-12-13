"""Interfaces for structured model calls. Vendor SDKs stay in the client."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel


class ModelTransport(Protocol):
    """Raw completion for one provider. Returns model text, not parsed JSON."""

    async def complete_text(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
    ) -> str:
        """Return the provider's raw text for this prompt and JSON schema."""


class StructuredLLM(Protocol):
    """One structured completion. Callers never import a vendor SDK."""

    async def complete_structured(
        self,
        system: str,
        user: str,
        schema: type[BaseModel],
        allowed_fields: frozenset[str] | None = None,
    ) -> dict[str, Any]:
        """Return a dict that validates against ``schema``.

        Raises:
            LlmOutputError: The provider response is not valid JSON for the schema
                after one retry.
        """

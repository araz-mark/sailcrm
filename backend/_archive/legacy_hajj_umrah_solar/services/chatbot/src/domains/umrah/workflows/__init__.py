"""Register catalog and custom Umrah workflows."""

from __future__ import annotations

from backend.services.chatbot.src.domains.registry import DomainRegistry
from backend.services.chatbot.src.domains.umrah.workflows.catalog import (
    catalog_workflow,
)
from backend.services.chatbot.src.domains.umrah.workflows.custom import custom_workflow


def register_umrah(registry: DomainRegistry) -> None:
    """Add both Umrah workflows. The orchestrator resolves them by type."""
    registry.register(custom_workflow())
    registry.register(catalog_workflow())

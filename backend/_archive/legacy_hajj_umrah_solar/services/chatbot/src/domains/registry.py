"""Map a lead type and subtype to one workflow definition."""

from __future__ import annotations

from backend.services.chatbot.src.core.workflow.models import WorkflowDefinition


class DomainRegistry:
    """Workflow lookup. Adding a domain registers a definition here."""

    def __init__(self) -> None:
        self._definitions: dict[tuple[str, str | None], WorkflowDefinition] = {}

    def register(self, definition: WorkflowDefinition) -> None:
        """Store one workflow for its lead type and subtype."""
        self._definitions[(definition.lead_type, definition.sub_type)] = definition

    def resolve(
        self,
        lead_type: str | None,
        sub_type: str | None,
    ) -> WorkflowDefinition | None:
        """Return the definition for this pair, or none when nothing is registered."""
        if not lead_type:
            return None
        return self._definitions.get((lead_type, sub_type))

    def definitions(self) -> tuple[WorkflowDefinition, ...]:
        """Every registered workflow. Used to bound extraction before a type is stored."""
        return tuple(self._definitions.values())

    def union_fields(self, lead_type: str | None = None) -> frozenset[str]:
        """Field names extraction may fill for one lead type, or for every type."""
        names: set[str] = set()
        for definition in self._definitions.values():
            if lead_type is not None and definition.lead_type != lead_type:
                continue
            names.update(definition.collectible_fields())
        return frozenset(names)


def build_registry() -> DomainRegistry:
    """Register the workflows this process can run."""
    from backend.services.chatbot.src.domains.flights.workflows import register_flights
    from backend.services.chatbot.src.domains.hotels.workflows import register_hotels
    from backend.services.chatbot.src.domains.umrah.workflows import register_umrah
    from backend.services.chatbot.src.domains.visas.workflows import register_visas

    registry = DomainRegistry()
    register_umrah(registry)
    register_flights(registry)
    register_visas(registry)
    register_hotels(registry)
    return registry

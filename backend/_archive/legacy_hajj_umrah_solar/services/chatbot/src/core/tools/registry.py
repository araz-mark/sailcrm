"""Named tools the executor is allowed to call."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel

from backend.services.chatbot.src.core.tools.models import ToolCallInput

ToolHandler = Callable[[ToolCallInput], dict | Awaitable[dict]]


@dataclass(frozen=True)
class RegisteredTool:
    """One tool: a name, a Pydantic input model, and a handler."""

    name: str
    input_model: type[BaseModel]
    handler: ToolHandler
    requires_complete: bool = False


class ToolRegistry:
    """Lookup of tools this process can run."""

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, tool: RegisteredTool) -> None:
        """Store one tool under its name."""
        self._tools[tool.name] = tool

    def get(self, name: str) -> RegisteredTool | None:
        """Return the tool, or none when the name is unknown."""
        return self._tools.get(name)


def build_production_registry() -> ToolRegistry:
    """Register calculator, catalog, and CRM tools that call other services."""
    from backend.services.chatbot.src.domains.flights.schemas import QUOTE_FLIGHT
    from backend.services.chatbot.src.domains.hotels.schemas import QUOTE_HOTEL
    from backend.services.chatbot.src.domains.umrah.schemas import (
        CALCULATE_CUSTOM_PACKAGE,
        SEARCH_CATALOG_PACKAGES,
    )
    from backend.services.chatbot.src.domains.visas.schemas import QUOTE_VISA
    from backend.services.chatbot.src.integrations.calculator.client import (
        CalculatorClient,
    )
    from backend.services.chatbot.src.integrations.catalog.client import (
        CatalogClient,
    )
    from backend.services.chatbot.src.integrations.crm.client import CrmClient
    from backend.services.chatbot.src.tools.crm.assign_lead import assign_lead
    from backend.services.chatbot.src.tools.crm.create_lead import create_lead
    from backend.services.chatbot.src.tools.crm.update_lead import update_lead
    from backend.services.chatbot.src.tools.flights.quote import quote_flight
    from backend.services.chatbot.src.tools.hotels.quote import quote_hotel
    from backend.services.chatbot.src.tools.visas.quote import quote_visa
    from backend.services.chatbot.src.tools.umrah.catalog_search import (
        search_catalog_packages,
    )
    from backend.services.chatbot.src.tools.umrah.package_calculator import (
        calculate_custom_package,
    )

    calculator = CalculatorClient()
    catalog = CatalogClient()
    crm = CrmClient()
    registry = ToolRegistry()
    registry.register(
        RegisteredTool(
            name=CALCULATE_CUSTOM_PACKAGE,
            input_model=ToolCallInput,
            handler=lambda payload: calculate_custom_package(
                payload, client=calculator
            ),
            requires_complete=True,
        )
    )
    registry.register(
        RegisteredTool(
            name=SEARCH_CATALOG_PACKAGES,
            input_model=ToolCallInput,
            handler=lambda payload: search_catalog_packages(payload, client=catalog),
            requires_complete=True,
        )
    )
    registry.register(
        RegisteredTool(
            name=QUOTE_FLIGHT,
            input_model=ToolCallInput,
            handler=lambda payload: quote_flight(
                payload, calculator=calculator, crm=crm
            ),
            requires_complete=True,
        )
    )
    registry.register(
        RegisteredTool(
            name=QUOTE_VISA,
            input_model=ToolCallInput,
            handler=lambda payload: quote_visa(payload, calculator=calculator, crm=crm),
            requires_complete=True,
        )
    )
    registry.register(
        RegisteredTool(
            name=QUOTE_HOTEL,
            input_model=ToolCallInput,
            handler=lambda payload: quote_hotel(
                payload, calculator=calculator, crm=crm
            ),
            requires_complete=True,
        )
    )
    registry.register(
        RegisteredTool(
            name="create_lead",
            input_model=ToolCallInput,
            handler=lambda payload: create_lead(payload, client=crm),
        )
    )
    registry.register(
        RegisteredTool(
            name="update_lead",
            input_model=ToolCallInput,
            handler=lambda payload: update_lead(payload, client=crm),
        )
    )
    registry.register(
        RegisteredTool(
            name="assign_lead",
            input_model=ToolCallInput,
            handler=lambda payload: assign_lead(payload, client=crm),
        )
    )
    return registry

"""Phase 7: tools call calculator, catalog, and CRM clients."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from backend.services.chatbot.src.base.exceptions import ToolNotAllowedError
from backend.services.chatbot.src.core.extraction.extractor import Extractor
from backend.services.chatbot.src.core.extraction.service import ExtractionService
from backend.services.chatbot.src.core.intent.classifier import IntentClassifier
from backend.services.chatbot.src.core.intent.service import IntentService
from backend.services.chatbot.src.core.llm.client import LLMClient
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.orchestration.orchestrator import Orchestrator
from backend.services.chatbot.src.core.tools.executor import ToolExecutor
from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.core.tools.registry import (
    RegisteredTool,
    ToolRegistry,
)
from backend.services.chatbot.src.core.understanding import UnderstandingService
from backend.services.chatbot.src.core.validation.service import ValidationService
from backend.services.chatbot.src.core.workflow.models import (
    QuestionGroup,
    WorkflowDefinition,
)
from backend.services.chatbot.src.domain.models import (
    ChatbotQualification,
    ChatbotWorkflowExecution,
)
from backend.services.chatbot.src.domains.registry import DomainRegistry
from backend.services.chatbot.src.integrations.calculator.client import (
    CalculatorClient,
    map_custom_qualification,
    ziyarat_vehicle,
)
from backend.services.chatbot.src.integrations.catalog.client import CatalogClient
from backend.services.chatbot.src.integrations.http import ServiceResponse
from backend.services.chatbot.src.tools.crm.create_lead import create_lead
from backend.services.chatbot.src.tools.umrah.catalog_search import (
    search_catalog_packages,
)
from backend.services.chatbot.src.tools.umrah.package_calculator import (
    CALCULATOR_UNAVAILABLE,
    calculate_custom_package,
)

_TENANT = "tenant-a"
_QUALIFICATION = {
    "adults": 2,
    "children": 1,
    "infants": 0,
    "departure_city": "Lahore",
    "departure_date": "2026-12-15",
    "return_date": "2026-12-25",
    "makkah_nights": 6,
    "madinah_nights": 4,
    "makkah_hotel_category": "4_star",
    "madinah_hotel_category": "3_star",
    "room_type": "double",
    "sharing_type": "private",
    "transport_type": "none",
    "ziyarat_required": True,
    "ziyarat_type": "private",
}


class _Memory:
    def __init__(self) -> None:
        self.executions: list[Any] = []
        self.workflows: dict[tuple[str, UUID], Any] = {}

    async def add_tool_execution(self, execution: Any) -> Any:
        self.executions.append(execution)
        return execution

    async def get_workflow(self, tenant_id: str, conversation_id: UUID) -> Any:
        return self.workflows.get((tenant_id, conversation_id))

    async def add_workflow(self, workflow: ChatbotWorkflowExecution) -> Any:
        self.workflows[(workflow.tenant_id, workflow.conversation_id)] = workflow
        return workflow

    async def flush(self) -> None:
        return None

    async def get_summary(self, tenant_id: str, conversation_id: UUID) -> None:
        del tenant_id, conversation_id
        return None

    async def add_field_audit(self, audit: Any) -> Any:
        return audit


class _Conversations:
    def __init__(self) -> None:
        self.lead_ids: dict[tuple[str, UUID], UUID] = {}

    async def set_lead_id(
        self,
        tenant_id: str,
        conversation_id: UUID,
        lead_id: UUID,
    ) -> None:
        self.lead_ids[(tenant_id, conversation_id)] = lead_id

    async def get_by_id(self, tenant_id: str, conversation_id: UUID) -> Any:
        return SimpleNamespace(
            phone_number="+923001112233",
            lead_id=self.lead_ids.get((tenant_id, conversation_id)),
        )


class _Crm:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.lead_id = uuid4()

    async def create_lead(self, body: dict[str, Any]) -> ServiceResponse:
        self.calls.append(("create", body))
        return ServiceResponse(201, {"id": str(self.lead_id)})

    async def update_lead(self, lead_id: UUID, body: dict[str, Any]) -> ServiceResponse:
        self.calls.append(("update", str(lead_id), body))
        return ServiceResponse(200, {"id": str(lead_id)})

    async def assign_lead(self, lead_id: UUID, body: dict[str, Any]) -> ServiceResponse:
        self.calls.append(("assign", str(lead_id), body))
        return ServiceResponse(200, {"id": str(lead_id)})


class _QueueTransport:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)

    async def complete_text(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
    ) -> str:
        del system, user, schema
        return self.responses.pop(0)


def _payload(**overrides: Any) -> ToolCallInput:
    data: dict[str, Any] = {
        "tenant_id": _TENANT,
        "pricing_context": "client",
        "qualification": dict(_QUALIFICATION),
        "conversation_id": uuid4(),
        "phone_number": "+923001112233",
        "lead_type": "umrah",
        "sub_type": "custom",
        "summary": {"customer_intent": "provide_information"},
        "missing_fields": [],
    }
    data.update(overrides)
    return ToolCallInput.model_validate(data)


def test_mapping_uses_calculator_names_and_selects_a_vehicle() -> None:
    original = dict(_QUALIFICATION)
    mapped = map_custom_qualification(original)

    assert original == _QUALIFICATION
    assert "makkah_nights" not in mapped
    assert mapped["makkah_days"] == 6
    assert mapped["madinah_days"] == 4
    assert mapped["stay_legs"] == [
        {"city": "makkah", "nights": 6},
        {"city": "madinah", "nights": 4},
    ]
    assert mapped["makkah_package_category"] == "4_star"
    assert mapped["transport_required"] is False
    assert mapped["transport_type"] == ""
    assert mapped["include_ziyarat"] is True
    assert mapped["ziyarat_selections"] == [
        {"city": "makkah", "vehicle_type": "sedan"},
        {"city": "madinah", "vehicle_type": "sedan"},
    ]
    assert ziyarat_vehicle(4, 2, 1) == "staria_h1"
    assert ziyarat_vehicle(10, 0, 0) == "hiace"
    assert ziyarat_vehicle(30, 0, 0) == "bus"

    private = dict(_QUALIFICATION)
    private["transport_type"] = "private"
    private["ziyarat_required"] = False
    mapped_private = map_custom_qualification(private)
    assert mapped_private["transport_required"] is True
    assert mapped_private["transport_type"] == "private"
    assert mapped_private["include_ziyarat"] is False
    assert mapped_private["ziyarat_selections"] == []


def test_quote_total_matches_a_direct_calculator_call() -> None:
    posted: list[dict[str, Any]] = []

    async def transport(
        method: str,
        url: str,
        body: dict[str, Any] | None,
        params: dict[str, Any] | None,
    ) -> ServiceResponse:
        del method, url, params
        assert body is not None
        posted.append(body)
        return ServiceResponse(
            200,
            {
                "currency": "PKR",
                "total": 910000,
                "hotels": [{"name": "Makkah", "selling_price": 400000}],
                "visa": {"name": "Visa", "selling_price": 20000},
                "transport": {},
            },
        )

    async def run() -> None:
        client = CalculatorClient(
            base_url="http://calculator.test", transport=transport
        )
        qualification = dict(_QUALIFICATION)
        direct = await client.quote(
            tenant_id=_TENANT,
            pricing_context="client",
            qualification=qualification,
        )
        tool = await calculate_custom_package(
            _payload(qualification=qualification),
            client=client,
        )
        assert tool["success"] is True
        assert tool["data"]["total"] == direct.body["total"]
        assert tool["data"]["pricing_context"] == "client"
        assert tool["data"]["currency"] == "PKR"
        assert posted[0]["calculation"] == posted[1]["calculation"]
        assert posted[0]["pricing_context"] == "client"
        assert qualification["makkah_nights"] == 6
        assert "makkah_days" not in qualification

    asyncio.run(run())


def test_calculator_timeout_and_5xx_return_a_stable_error() -> None:
    async def timeout(
        method: str,
        url: str,
        body: dict[str, Any] | None,
        params: dict[str, Any] | None,
    ) -> ServiceResponse:
        del method, url, body, params
        raise httpx.TimeoutException("timed out")

    async def unavailable(
        method: str,
        url: str,
        body: dict[str, Any] | None,
        params: dict[str, Any] | None,
    ) -> ServiceResponse:
        del method, url, body, params
        return ServiceResponse(503, {})

    async def run() -> None:
        timed = CalculatorClient(base_url="http://calculator.test", transport=timeout)
        down = CalculatorClient(
            base_url="http://calculator.test", transport=unavailable
        )
        first = await calculate_custom_package(_payload(), client=timed)
        second = await calculate_custom_package(_payload(), client=down)
        assert first["success"] is False
        assert second["success"] is False
        assert first["data"]["error_code"] == CALCULATOR_UNAVAILABLE
        assert second["data"]["error_code"] == CALCULATOR_UNAVAILABLE

    asyncio.run(run())


def test_missing_required_field_blocks_the_calculator() -> None:
    memory = _Memory()
    called = {"count": 0}

    async def handler(payload: ToolCallInput) -> dict[str, Any]:
        called["count"] += 1
        del payload
        return {"success": True, "tool": "calculate_custom_package", "data": {}}

    executor = ToolExecutor(
        ToolRegistry(),
        memory,  # type: ignore[arg-type]
        _Conversations(),  # type: ignore[arg-type]
    )
    executor._registry.register(
        RegisteredTool(
            name="calculate_custom_package",
            input_model=ToolCallInput,
            handler=handler,
            requires_complete=True,
        )
    )

    def run() -> None:
        with pytest.raises(ToolNotAllowedError):
            asyncio.run(
                executor.execute(
                    "calculate_custom_package",
                    allowed_tools=("calculate_custom_package",),
                    payload=_payload(missing_fields=["room_type"]).model_dump(
                        mode="json"
                    ),
                )
            )

    run()
    assert called["count"] == 0
    assert memory.executions == []


def test_unknown_tool_is_not_allowed() -> None:
    executor = ToolExecutor(
        ToolRegistry(),
        _Memory(),  # type: ignore[arg-type]
        _Conversations(),  # type: ignore[arg-type]
    )
    with pytest.raises(ToolNotAllowedError):
        asyncio.run(
            executor.execute(
                "missing_tool",
                allowed_tools=("missing_tool",),
                payload=_payload().model_dump(mode="json"),
            )
        )


def test_creating_a_lead_twice_updates_the_same_id() -> None:
    crm = _Crm()
    memory = _Memory()
    conversations = _Conversations()
    registry = ToolRegistry()
    registry.register(
        RegisteredTool(
            name="create_lead",
            input_model=ToolCallInput,
            handler=lambda payload: create_lead(payload, client=crm),  # type: ignore[arg-type]
        )
    )
    executor = ToolExecutor(
        registry,
        memory,  # type: ignore[arg-type]
        conversations,  # type: ignore[arg-type]
    )
    conversation_id = uuid4()

    async def run() -> dict[str, Any]:
        first = await executor.execute(
            "create_lead",
            allowed_tools=("create_lead",),
            payload=_payload(
                conversation_id=conversation_id,
                summary={"customer_intent": "book"},
            ).model_dump(mode="json"),
        )
        stored = conversations.lead_ids[(_TENANT, conversation_id)]
        second = await executor.execute(
            "create_lead",
            allowed_tools=("create_lead",),
            payload=_payload(
                conversation_id=conversation_id,
                lead_id=stored,
            ).model_dump(mode="json"),
        )
        return {"first": first, "second": second}

    result = asyncio.run(run())
    assert result["first"]["data"]["lead_id"] == str(crm.lead_id)
    assert result["second"]["data"]["lead_id"] == str(crm.lead_id)
    assert crm.calls[0][0] == "create"
    assert crm.calls[1][0] == "update"
    assert crm.calls[1][1] == str(crm.lead_id)
    assert crm.calls[0][1]["lead_type"] == "custom_umrah"
    assert crm.calls[0][1]["qualification"]["makkah_nights"] == 6
    assert crm.calls[0][1]["summary"]["customer_intent"] == "book"
    assert len(memory.executions) == 2


def test_tool_failure_keeps_qualification_fields() -> None:
    memory = _Memory()
    fields = {"city": "Lahore"}
    qualification = ChatbotQualification(
        tenant_id=_TENANT,
        conversation_id=uuid4(),
        lead_type="umrah",
        sub_type="custom",
        fields=dict(fields),
        missing_fields=[],
        status="qualifying",
    )
    registry = DomainRegistry()
    registry.register(
        WorkflowDefinition(
            workflow_id="sample.quote",
            lead_type="umrah",
            sub_type="custom",
            required_fields=("city",),
            question_groups=(QuestionGroup(("city",), "city"),),
            allowed_tools=("calculate_custom_package",),
            completion_tool="calculate_custom_package",
        )
    )
    tool_registry = ToolRegistry()

    async def fail(payload: ToolCallInput) -> dict[str, Any]:
        del payload
        return {
            "success": False,
            "tool": "calculate_custom_package",
            "data": {"error_code": CALCULATOR_UNAVAILABLE},
        }

    tool_registry.register(
        RegisteredTool(
            name="calculate_custom_package",
            input_model=ToolCallInput,
            handler=fail,
            requires_complete=True,
        )
    )
    service_memory = MemoryService(memory)  # type: ignore[arg-type]
    client = LLMClient(
        _QueueTransport(
            [
                json.dumps(
                    {
                        "lead_type": "umrah",
                        "sub_type": "custom",
                        "intent": "provide_information",
                        "confidence": 0.95,
                    }
                ),
                json.dumps(
                    {
                        "intent": "provide_information",
                        "extracted_fields": {},
                        "corrections": [],
                        "questions": [],
                        "user_request": None,
                        "confidence": 0.95,
                    }
                ),
            ]
        )
    )
    orchestrator = Orchestrator(
        UnderstandingService(
            IntentService(IntentClassifier(client)),
            ExtractionService(Extractor(client)),
            ValidationService(service_memory),
            registry=registry,
        ),
        registry,
        service_memory,
        executor=ToolExecutor(
            tool_registry,
            service_memory,
            _Conversations(),  # type: ignore[arg-type]
        ),
        conversations=_Conversations(),  # type: ignore[arg-type]
    )

    async def run() -> Any:
        return await orchestrator.handle_turn(
            qualification,
            message="what is the total",
            pricing_context="client",
        )

    result = asyncio.run(run())
    assert qualification.fields == fields
    assert result.tool_result is not None
    assert result.tool_result["success"] is False
    assert result.tool_result["data"]["error_code"] == CALCULATOR_UNAVAILABLE
    assert memory.executions[0].success is False


def test_catalog_search_returns_only_ids_names_and_prices() -> None:
    async def transport(
        method: str,
        url: str,
        body: dict[str, Any] | None,
        params: dict[str, Any] | None,
    ) -> ServiceResponse:
        del method, url, body
        assert params is not None
        assert params["tenant_id"] == _TENANT
        assert params["package_category"] == "5_star"
        assert params["departure_city"] == "Lahore"
        return ServiceResponse(
            200,
            {
                "items": [
                    {
                        "id": "pkg-1",
                        "package_name": "Ramadan Umrah",
                        "currency": "PKR",
                        "price_double": "320000",
                        "price_triple": "300000",
                        "price_quad": "280000",
                        "price_quint": "260000",
                        "price_sharing": "240000",
                        "image_url": "https://example.test/secret.jpg",
                        "makkah_hotel_name": "Hidden Hotel",
                    }
                ]
            },
        )

    async def run() -> dict[str, Any]:
        client = CatalogClient(base_url="http://package.test", transport=transport)
        return await search_catalog_packages(
            _payload(
                lead_type="umrah",
                sub_type="catalog",
                qualification={
                    "hotel_category": "5_star",
                    "departure_city": "Lahore",
                    "adults": 2,
                },
            ),
            client=client,
        )

    result = asyncio.run(run())
    package = result["data"]["packages"][0]
    assert package == {
        "id": "pkg-1",
        "name": "Ramadan Umrah",
        "currency": "PKR",
        "price_double": "320000",
        "price_triple": "300000",
        "price_quad": "280000",
        "price_quint": "260000",
        "price_sharing": "240000",
    }
    assert result["data"]["pricing_context"] == "client"

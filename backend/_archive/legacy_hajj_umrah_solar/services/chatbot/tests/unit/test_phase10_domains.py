"""Phase 10: flight, visa, and hotel qualify on the shared engine."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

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
from backend.services.chatbot.src.core.workflow.engine import WorkflowEngine
from backend.services.chatbot.src.domain.enums import WorkflowAction
from backend.services.chatbot.src.domain.models import (
    ChatbotFieldAudit,
    ChatbotQualification,
    ChatbotSummary,
    ChatbotToolExecution,
    ChatbotWorkflowExecution,
)
from backend.services.chatbot.src.domains.flights.calculation import (
    map_flight_qualification,
)
from backend.services.chatbot.src.domains.flights.questions import FLIGHT_TYPE_EXAMPLE
from backend.services.chatbot.src.domains.flights.schemas import QUOTE_FLIGHT
from backend.services.chatbot.src.domains.flights.validation import FlightValidator
from backend.services.chatbot.src.domains.flights.workflows import flight_workflow
from backend.services.chatbot.src.domains.hotels.calculation import (
    map_hotel_qualification,
)
from backend.services.chatbot.src.domains.hotels.schemas import QUOTE_HOTEL
from backend.services.chatbot.src.domains.hotels.validation import HotelValidator
from backend.services.chatbot.src.domains.hotels.workflows import hotel_workflow
from backend.services.chatbot.src.domains.questions import example_for
from backend.services.chatbot.src.domains.registry import build_registry
from backend.services.chatbot.src.domains.visas.schemas import QUOTE_VISA
from backend.services.chatbot.src.domains.visas.validation import VisaValidator
from backend.services.chatbot.src.domains.visas.workflows import visa_workflow
from backend.services.chatbot.src.tools.flights.quote import quote_flight


class _Repo:
    def __init__(self) -> None:
        self.workflows: dict[tuple[str, UUID], ChatbotWorkflowExecution] = {}
        self.summaries: dict[tuple[str, UUID], ChatbotSummary] = {}
        self.audits: list[ChatbotFieldAudit] = []
        self.executions: list[ChatbotToolExecution] = []

    async def get_workflow(
        self, tenant_id: str, conversation_id: UUID
    ) -> ChatbotWorkflowExecution | None:
        return self.workflows.get((tenant_id, conversation_id))

    async def add_workflow(
        self, workflow: ChatbotWorkflowExecution
    ) -> ChatbotWorkflowExecution:
        self.workflows[(workflow.tenant_id, workflow.conversation_id)] = workflow
        return workflow

    async def get_summary(
        self, tenant_id: str, conversation_id: UUID
    ) -> ChatbotSummary | None:
        return self.summaries.get((tenant_id, conversation_id))

    async def add_summary(self, summary: ChatbotSummary) -> ChatbotSummary:
        self.summaries[(summary.tenant_id, summary.conversation_id)] = summary
        return summary

    async def add_field_audit(self, audit: ChatbotFieldAudit) -> ChatbotFieldAudit:
        self.audits.append(audit)
        return audit

    async def add_tool_execution(
        self, execution: ChatbotToolExecution
    ) -> ChatbotToolExecution:
        self.executions.append(execution)
        return execution

    async def flush(self) -> None:
        return None


class _Conversations:
    async def set_lead_id(
        self, tenant_id: str, conversation_id: UUID, lead_id: UUID
    ) -> None:
        del tenant_id, conversation_id, lead_id


class _QueueTransport:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)

    async def complete_text(
        self, *, system: str, user: str, schema: dict[str, Any]
    ) -> str:
        del system, user, schema
        return self.responses.pop(0)


def _qualification(**fields: Any) -> ChatbotQualification:
    return ChatbotQualification(
        tenant_id="tenant-a",
        conversation_id=uuid4(),
        fields=dict(fields),
        missing_fields=[],
        status="qualifying",
    )


def _intent(lead_type: str | None, sub_type: str | None, intent: str) -> str:
    return json.dumps(
        {
            "lead_type": lead_type,
            "sub_type": sub_type,
            "intent": intent,
            "confidence": 0.95,
        }
    )


def _extraction(fields: dict[str, Any] | None = None) -> str:
    return json.dumps(
        {
            "intent": "provide_information",
            "extracted_fields": fields or {},
            "corrections": [],
            "questions": [],
            "user_request": None,
            "confidence": 0.95,
        }
    )


def _orchestrator(responses: list[str]) -> tuple[Orchestrator, _Repo]:
    repo = _Repo()
    memory = MemoryService(repo)  # type: ignore[arg-type]
    client = LLMClient(_QueueTransport(responses))
    understanding = UnderstandingService(
        IntentService(IntentClassifier(client)),
        ExtractionService(Extractor(client)),
        ValidationService(
            memory,  # type: ignore[arg-type]
            domains=[FlightValidator(), VisaValidator(), HotelValidator()],
        ),
        registry=build_registry(),
    )
    return Orchestrator(understanding, build_registry(), memory), repo


def test_registered_workflows_cover_flight_visa_and_hotel() -> None:
    registry = build_registry()
    assert registry.resolve("flight", None) is not None
    assert registry.resolve("visa", None) is not None
    assert registry.resolve("hotel", None) is not None
    assert registry.resolve("umrah", "custom") is not None


def test_one_way_flight_does_not_ask_for_a_return_date() -> None:
    decision = WorkflowEngine().decide(
        fields={"flight_type": "one_way"},
        definition=flight_workflow(),
    )
    assert "return_date" not in decision.missing_fields
    assert decision.field_names == ("destination",)
    assert (
        example_for("flight", None, decision.field_names)
        == "Which city are you flying to?"
    )


def test_return_flight_asks_for_both_dates() -> None:
    decision = WorkflowEngine().decide(
        fields={
            "flight_type": "return",
            "destination": "Jeddah",
            "departure_city": "Lahore",
        },
        definition=flight_workflow(),
    )
    assert decision.field_names == ("departure_date", "return_date")


def test_flight_example_asks_one_way_or_return_first() -> None:
    decision = WorkflowEngine().decide(fields={}, definition=flight_workflow())
    assert decision.field_names == ("flight_type",)
    assert example_for("flight", None, decision.field_names) == FLIGHT_TYPE_EXAMPLE


def test_one_way_drops_a_return_date_and_defaults_passengers() -> None:
    outcome = FlightValidator().validate(
        current_fields={"return_date": "2026-12-20"},
        updates={
            "flight_type": "one way",
            "adults": 2,
            "return_date": "2026-12-28",
        },
        sub_type=None,
    )
    assert outcome.accepted["flight_type"] == "one_way"
    assert outcome.accepted["adults"] == 2
    assert outcome.accepted["children"] == 0
    assert outcome.accepted["infants"] == 0
    assert "return_date" not in outcome.accepted
    assert outcome.removed == ["return_date"]


def test_flight_mapper_uses_the_departure_date_for_a_one_way_ticket() -> None:
    body = map_flight_qualification(
        {
            "flight_type": "one_way",
            "destination": "Jeddah",
            "departure_city": "Lahore",
            "departure_date": "2026-12-01",
            "adults": 2,
        }
    )
    assert body["flights_required"] is True
    assert body["hotels_required"] is False
    assert body["visas_required"] is False
    assert body["return_date"] == "2026-12-01"
    assert body["arrival_city"] == "Jeddah"


def test_visa_days_must_be_30_60_or_90() -> None:
    rejected = VisaValidator().validate(
        current_fields={},
        updates={"visa_days": "45 days"},
        sub_type=None,
    )
    assert "visa_days" not in rejected.accepted
    accepted = VisaValidator().validate(
        current_fields={},
        updates={
            "visa_days": "60 days",
            "visa_transport_option": "with transport",
            "adults": 1,
        },
        sub_type=None,
    )
    assert accepted.accepted["visa_days"] == 60
    assert accepted.accepted["visa_transport_option"] == "with_transport"
    decision = WorkflowEngine().decide(fields={}, definition=visa_workflow())
    assert decision.field_names[0] == "adults"
    assert decision.action == WorkflowAction.ASK_FIELD.value


def test_hotel_makkah_only_skips_madinah_and_selects_the_stay() -> None:
    outcome = HotelValidator().validate(
        current_fields={},
        updates={
            "makkah_check_in": "2026-12-01",
            "makkah_check_out": "2026-12-05",
            "madinah_check_in": "nahi",
        },
        sub_type=None,
    )
    assert outcome.accepted["makkah_check_in"] == "2026-12-01"
    assert outcome.accepted["madinah_declined"] is True
    assert outcome.accepted["stay_selected"] is True
    assert "madinah_check_in" not in outcome.accepted
    decision = WorkflowEngine().decide(
        fields={
            "makkah_check_in": "2026-12-01",
            "makkah_check_out": "2026-12-05",
            "madinah_declined": True,
            "stay_selected": True,
        },
        definition=hotel_workflow(),
    )
    assert "madinah_check_in" not in decision.missing_fields
    assert decision.field_names == ("hotel_category",)


def test_hotel_without_a_city_still_asks_which_city() -> None:
    outcome = HotelValidator().validate(
        current_fields={},
        updates={"makkah_check_in": "no", "madinah_check_in": "none"},
        sub_type=None,
    )
    assert "stay_selected" not in outcome.accepted
    decision = WorkflowEngine().decide(
        fields={"makkah_declined": True, "madinah_declined": True},
        definition=hotel_workflow(),
    )
    assert decision.field_names == ("stay_selected",)


def test_hotel_mapper_sends_only_the_city_being_stayed_in() -> None:
    body = map_hotel_qualification(
        {
            "makkah_check_in": "2026-12-01",
            "makkah_check_out": "2026-12-05",
            "madinah_declined": True,
            "hotel_category": "4_star",
            "room_type": "quad",
            "sharing_type": "private",
            "stay_selected": True,
        }
    )
    assert body["hotels_required"] is True
    assert body["flights_required"] is False
    assert body["stay_legs"] == [{"city": "makkah", "nights": 4}]
    assert body["makkah_package_category"] == "4_star"
    assert body["madinah_package_category"] == "4_star"
    assert body["room_type"] == "quad"
    assert body["adults"] == 1


def test_incomplete_flight_does_not_call_the_quote_tool() -> None:
    decision = WorkflowEngine().decide(
        fields={"flight_type": "one_way"},
        definition=flight_workflow(),
    )
    assert decision.action == WorkflowAction.ASK_FIELD.value
    assert decision.tool_name is None


def test_missing_flight_field_blocks_the_quote_tool() -> None:
    called = {"count": 0}

    async def handler(payload: ToolCallInput) -> dict[str, Any]:
        called["count"] += 1
        return await quote_flight(payload)

    registry = ToolRegistry()
    registry.register(
        RegisteredTool(
            name=QUOTE_FLIGHT,
            input_model=ToolCallInput,
            handler=handler,
            requires_complete=True,
        )
    )
    executor = ToolExecutor(
        registry,
        _Repo(),  # type: ignore[arg-type]
        _Conversations(),  # type: ignore[arg-type]
    )
    with pytest.raises(ToolNotAllowedError):
        asyncio.run(
            executor.execute(
                QUOTE_FLIGHT,
                allowed_tools=(QUOTE_FLIGHT,),
                payload={
                    "tenant_id": "tenant-a",
                    "pricing_context": "client",
                    "qualification": {"flight_type": "one_way"},
                    "conversation_id": str(uuid4()),
                    "missing_fields": ["destination"],
                },
            )
        )
    assert called["count"] == 0


@pytest.mark.asyncio
async def test_topic_switch_starts_flight_without_umrah_hotel_fields() -> None:
    orchestrator, repo = _orchestrator(
        [
            _intent("flight", None, "provide_information"),
            _extraction({"destination": "Jeddah", "makkah_hotel_category": "4_star"}),
        ]
    )
    qualification = _qualification(
        adults=2,
        makkah_hotel_category="4_star",
        room_type="quad",
    )
    qualification.lead_type = "umrah"
    qualification.sub_type = "custom"

    result = await orchestrator.handle_turn(
        qualification,
        message="Mujhe flight chahiye Jeddah.",
    )

    summary = repo.summaries[(qualification.tenant_id, qualification.conversation_id)]
    workflow = repo.workflows[(qualification.tenant_id, qualification.conversation_id)]
    assert qualification.lead_type == "flight"
    assert qualification.sub_type is None
    assert qualification.fields == {"destination": "Jeddah"}
    assert "makkah_hotel_category" not in qualification.fields
    assert summary.summary["lead_type"] == "umrah"
    assert summary.summary["requirements"]["makkah_hotel_category"] == "4_star"
    assert workflow.workflow_id == "flight.inquiry"
    assert result.action == WorkflowAction.ASK_FIELD.value
    assert result.field_names == ("flight_type",)


@pytest.mark.asyncio
async def test_completed_visa_calls_the_quote_tool() -> None:
    quoted = {"count": 0}

    def quote_visa_fixture(
        *,
        tenant_id: str,
        pricing_context: str,
        qualification: dict[str, Any],
    ) -> dict[str, Any]:
        del tenant_id, qualification
        quoted["count"] += 1
        return {
            "success": True,
            "tool": QUOTE_VISA,
            "data": {
                "currency": "PKR",
                "total": 25000,
                "lead_id": "lead-visa",
                "pricing_context": pricing_context,
            },
        }

    repo = _Repo()
    memory = MemoryService(repo)  # type: ignore[arg-type]
    client = LLMClient(
        _QueueTransport(
            [
                _intent("visa", None, "provide_information"),
                _extraction({}),
            ]
        )
    )
    understanding = UnderstandingService(
        IntentService(IntentClassifier(client)),
        ExtractionService(Extractor(client)),
        ValidationService(memory, domains=[VisaValidator()]),  # type: ignore[arg-type]
        registry=build_registry(),
    )
    orchestrator = Orchestrator(
        understanding,
        build_registry(),
        memory,
        tools={QUOTE_VISA: quote_visa_fixture},
    )
    qualification = _qualification(
        adults=2,
        children=0,
        infants=0,
        visa_transport_option="without_transport",
        visa_days=30,
    )
    qualification.lead_type = "visa"

    result = await orchestrator.handle_turn(qualification, message="Quote kar dein.")

    assert result.action == WorkflowAction.CALL_TOOL.value
    assert result.tool_result is not None
    assert result.tool_result["data"]["lead_id"] == "lead-visa"
    assert result.tool_result["data"]["total"] == 25000
    assert quoted["count"] == 1


def test_completed_hotel_and_flight_name_their_quote_tools() -> None:
    flight = WorkflowEngine().decide(
        fields={
            "flight_type": "return",
            "destination": "Jeddah",
            "departure_city": "Lahore",
            "departure_date": "2026-12-01",
            "return_date": "2026-12-10",
            "adults": 2,
            "children": 0,
            "infants": 0,
        },
        definition=flight_workflow(),
    )
    hotel = WorkflowEngine().decide(
        fields={
            "makkah_check_in": "2026-12-01",
            "makkah_check_out": "2026-12-05",
            "madinah_declined": True,
            "stay_selected": True,
            "hotel_category": "5_star",
            "room_type": "double",
            "sharing_type": "sharing",
        },
        definition=hotel_workflow(),
    )
    assert flight.action == WorkflowAction.CALL_TOOL.value
    assert flight.tool_name == QUOTE_FLIGHT
    assert hotel.action == WorkflowAction.CALL_TOOL.value
    assert hotel.tool_name == QUOTE_HOTEL

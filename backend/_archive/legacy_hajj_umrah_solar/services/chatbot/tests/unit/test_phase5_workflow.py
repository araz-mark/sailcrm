"""Phase 5: the workflow schema chooses the next action and persists it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from backend.services.chatbot.src.core.extraction.extractor import Extractor
from backend.services.chatbot.src.core.extraction.service import ExtractionService
from backend.services.chatbot.src.core.intent.classifier import IntentClassifier
from backend.services.chatbot.src.core.intent.service import IntentService
from backend.services.chatbot.src.core.llm.client import LLMClient
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.orchestration.orchestrator import Orchestrator
from backend.services.chatbot.src.core.understanding import UnderstandingService
from backend.services.chatbot.src.core.validation.service import ValidationService
from backend.services.chatbot.src.core.workflow.engine import WorkflowEngine
from backend.services.chatbot.src.core.workflow.models import (
    ConditionalField,
    QuestionGroup,
    WorkflowDefinition,
)
from backend.services.chatbot.src.domain.enums import (
    QualificationStatus,
    WorkflowAction,
    WorkflowStatus,
)
from backend.services.chatbot.src.domain.models import (
    ChatbotFieldAudit,
    ChatbotQualification,
    ChatbotSummary,
    ChatbotWorkflowExecution,
)
from backend.services.chatbot.src.domains.registry import DomainRegistry

_CUSTOM_FIELDS = (
    "adults",
    "children",
    "departure_city",
    "departure_date",
    "return_date",
    "makkah_nights",
    "madinah_nights",
    "makkah_hotel_category",
    "madinah_hotel_category",
    "room_type",
    "transport_type",
)


class _Repo:
    def __init__(self) -> None:
        self.workflows: dict[tuple[str, UUID], ChatbotWorkflowExecution] = {}
        self.summaries: dict[tuple[str, UUID], ChatbotSummary] = {}
        self.audits: list[ChatbotFieldAudit] = []

    async def get_workflow(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotWorkflowExecution | None:
        return self.workflows.get((tenant_id, conversation_id))

    async def add_workflow(
        self,
        workflow: ChatbotWorkflowExecution,
    ) -> ChatbotWorkflowExecution:
        self.workflows[(workflow.tenant_id, workflow.conversation_id)] = workflow
        return workflow

    async def get_summary(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotSummary | None:
        return self.summaries.get((tenant_id, conversation_id))

    async def add_summary(self, summary: ChatbotSummary) -> ChatbotSummary:
        self.summaries[(summary.tenant_id, summary.conversation_id)] = summary
        return summary

    async def add_field_audit(self, audit: ChatbotFieldAudit) -> ChatbotFieldAudit:
        self.audits.append(audit)
        return audit

    async def flush(self) -> None:
        return None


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
        if not self.responses:
            return "not json"
        return self.responses.pop(0)


def _custom_definition() -> WorkflowDefinition:
    return WorkflowDefinition(
        workflow_id="sample.custom",
        lead_type="umrah",
        sub_type="custom",
        required_fields=_CUSTOM_FIELDS,
        optional_fields=("infants",),
        dependencies=(
            ("departure_date", "makkah_nights"),
            ("return_date", "makkah_nights"),
            ("departure_date", "madinah_nights"),
            ("return_date", "madinah_nights"),
            ("adults", "room_type"),
            ("children", "room_type"),
        ),
        allowed_tools=("calculate_custom_package",),
        completion_tool="calculate_custom_package",
        hints={"makkah_nights": "makkah nights"},
    )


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


def _extraction(
    intent: str,
    fields: dict[str, Any] | None = None,
    questions: list[str] | None = None,
) -> str:
    return json.dumps(
        {
            "intent": intent,
            "extracted_fields": fields or {},
            "corrections": [],
            "questions": questions or [],
            "user_request": None,
            "confidence": 0.95,
        }
    )


def _orchestrator(
    responses: list[str],
    definitions: list[WorkflowDefinition],
) -> tuple[Orchestrator, _Repo]:
    repo = _Repo()
    memory = MemoryService(repo)  # type: ignore[arg-type]
    client = LLMClient(_QueueTransport(responses))
    registry = DomainRegistry()
    for definition in definitions:
        registry.register(definition)
    understanding = UnderstandingService(
        IntentService(IntentClassifier(client)),
        ExtractionService(Extractor(client)),
        ValidationService(memory),  # type: ignore[arg-type]
        registry=registry,
    )
    return Orchestrator(understanding, registry, memory), repo


def test_partial_custom_state_omits_filled_fields() -> None:
    decision = WorkflowEngine().decide(
        fields={
            "adults": 2,
            "children": 1,
            "departure_city": "Lahore",
            "departure_date": "2026-12-15",
            "return_date": "2026-12-28",
            "infants": 0,
        },
        definition=_custom_definition(),
    )

    assert decision.missing_fields == (
        "makkah_nights",
        "madinah_nights",
        "makkah_hotel_category",
        "madinah_hotel_category",
        "room_type",
        "transport_type",
    )
    assert "adults" not in decision.missing_fields
    assert "infants" not in decision.missing_fields
    assert decision.action == WorkflowAction.ASK_FIELD.value
    assert decision.field_name == "makkah_nights"
    assert decision.field_names == ("makkah_nights",)
    assert decision.hint == "makkah nights"
    assert not hasattr(decision, "question_number")


def test_dependencies_ask_for_traveller_counts_before_room_type() -> None:
    definition = WorkflowDefinition(
        workflow_id="sample.order",
        lead_type="umrah",
        sub_type="custom",
        required_fields=("room_type", "makkah_nights", "adults", "departure_date"),
        dependencies=(
            ("adults", "room_type"),
            ("departure_date", "makkah_nights"),
        ),
    )

    decision = WorkflowEngine().decide(fields={}, definition=definition)

    assert decision.missing_fields == (
        "adults",
        "room_type",
        "departure_date",
        "makkah_nights",
    )
    assert decision.field_name == "adults"


@pytest.mark.asyncio
async def test_side_question_pauses_and_resume_keeps_filled_fields() -> None:
    definition = WorkflowDefinition(
        workflow_id="sample.counts",
        lead_type="umrah",
        sub_type="custom",
        required_fields=("adults", "children", "departure_city"),
        hints={"children": "children"},
    )
    orchestrator, repo = _orchestrator(
        [
            _intent("umrah", "custom", "provide_information"),
            _extraction("provide_information", {"adults": 2}),
            _intent("umrah", "custom", "ask_side_question"),
            _extraction(
                "ask_side_question",
                questions=["package ka total kitna hoga?"],
            ),
            _intent("umrah", "custom", "provide_information"),
            _extraction("provide_information", {"children": 1}),
        ],
        [definition],
    )
    qualification = _qualification()

    first = await orchestrator.handle_turn(
        qualification,
        message="Hum 2 adults hain.",
    )
    paused = await orchestrator.handle_turn(
        qualification,
        message="Waise package ka total kitna hoga?",
    )
    workflow = repo.workflows[(qualification.tenant_id, qualification.conversation_id)]
    assert first.action == WorkflowAction.ASK_FIELD.value
    assert first.field_name == "children"
    assert paused.action == WorkflowAction.CLARIFY.value
    assert paused.workflow_status == WorkflowStatus.PAUSED.value
    assert paused.missing_fields == ("children", "departure_city")
    assert workflow.pause_reason == "side_question"
    assert qualification.fields == {"adults": 2}

    resumed = await orchestrator.handle_turn(
        qualification,
        message="1 child.",
    )

    assert resumed.action == WorkflowAction.ASK_FIELD.value
    assert resumed.field_name == "departure_city"
    assert resumed.workflow_status == WorkflowStatus.RUNNING.value
    assert workflow.pause_reason is None
    assert qualification.fields == {"adults": 2, "children": 1}
    assert len(repo.workflows) == 1


@pytest.mark.asyncio
async def test_stub_domain_runs_without_a_lead_type_branch() -> None:
    definition = WorkflowDefinition(
        workflow_id="sample.flight",
        lead_type="flight",
        sub_type=None,
        required_fields=("origin",),
        hints={"origin": "origin"},
    )
    orchestrator, repo = _orchestrator(
        [
            _intent("flight", None, "provide_information"),
            _extraction("provide_information", {"origin": "Lahore"}),
        ],
        [definition],
    )
    qualification = _qualification()

    result = await orchestrator.handle_turn(
        qualification,
        message="Lahore se flight chahiye.",
    )

    source = (
        Path(__file__).resolve().parents[2] / "src/core/orchestration/orchestrator.py"
    ).read_text(encoding="utf-8")
    workflow = repo.workflows[(qualification.tenant_id, qualification.conversation_id)]
    assert result.action == WorkflowAction.COMPLETE.value
    assert result.missing_fields == ()
    assert qualification.fields == {"origin": "Lahore"}
    assert qualification.lead_type == "flight"
    assert workflow.workflow_id == "sample.flight"
    for lead_name in ("umrah", "flight", "visa", "hotel"):
        assert lead_name not in source


@pytest.mark.asyncio
async def test_unimplemented_tool_keeps_qualification_fields() -> None:
    definition = WorkflowDefinition(
        workflow_id="sample.custom",
        lead_type="umrah",
        sub_type="custom",
        required_fields=("adults",),
        allowed_tools=("calculate_custom_package",),
        completion_tool="calculate_custom_package",
    )
    orchestrator, _repo = _orchestrator(
        [
            _intent("umrah", "custom", "provide_information"),
            _extraction("provide_information"),
        ],
        [definition],
    )
    qualification = _qualification(adults=2)
    qualification.lead_type = "umrah"
    qualification.sub_type = "custom"

    result = await orchestrator.handle_turn(
        qualification,
        message="Ab calculate kar dein.",
    )

    assert result.action == WorkflowAction.CALL_TOOL.value
    assert result.tool_result == {
        "success": False,
        "tool": "calculate_custom_package",
        "data": {"reason": "not_implemented"},
    }
    assert qualification.fields == {"adults": 2}
    assert qualification.status == QualificationStatus.COMPLETE.value


@pytest.mark.asyncio
async def test_topic_switch_snapshots_the_old_inquiry_and_starts_the_new_one() -> None:
    orchestrator, repo = _orchestrator(
        [
            _intent("flight", None, "provide_information"),
            _extraction("provide_information", {"origin": "Lahore"}),
        ],
        [
            _custom_definition(),
            WorkflowDefinition(
                workflow_id="sample.flight",
                lead_type="flight",
                sub_type=None,
                required_fields=("origin",),
            ),
        ],
    )
    qualification = _qualification(adults=2, makkah_hotel_category="4 star")
    qualification.lead_type = "umrah"
    qualification.sub_type = "custom"

    await orchestrator.handle_turn(
        qualification,
        message="Mujhe flight chahiye.",
    )

    summary = repo.summaries[(qualification.tenant_id, qualification.conversation_id)]
    workflow = repo.workflows[(qualification.tenant_id, qualification.conversation_id)]
    assert qualification.lead_type == "flight"
    assert qualification.sub_type is None
    assert "makkah_hotel_category" not in qualification.fields
    assert qualification.fields["origin"] == "Lahore"
    assert summary.summary["lead_type"] == "umrah"
    assert summary.summary["requirements"]["makkah_hotel_category"] == "4 star"
    assert summary.summary["requirements"]["adults"] == 2
    assert "topic_switch" in summary.summary["important_context"]
    assert workflow.workflow_id == "sample.flight"


@pytest.mark.asyncio
async def test_invalid_model_output_does_not_change_workflow_state() -> None:
    orchestrator, repo = _orchestrator([], [_custom_definition()])
    qualification = _qualification(adults=2)
    qualification.lead_type = "umrah"
    qualification.sub_type = "custom"
    qualification.missing_fields = ["children"]

    result = await orchestrator.handle_turn(qualification, message="2 adults")

    assert result.model_failed is True
    assert result.action is None
    assert qualification.fields == {"adults": 2}
    assert qualification.missing_fields == ["children"]
    assert repo.workflows == {}
    assert repo.audits == []


def _grouped_custom_definition() -> WorkflowDefinition:
    """Fixture for grouped qualification. This is not the Umrah domain module."""
    return WorkflowDefinition(
        workflow_id="sample.custom.groups",
        lead_type="sample",
        sub_type="grouped",
        required_fields=(
            "adults",
            "departure_city",
            "departure_date",
            "return_date",
            "makkah_nights",
            "madinah_nights",
            "makkah_hotel_category",
            "madinah_hotel_category",
            "room_type",
            "sharing_type",
            "transport_type",
            "ziyarat_required",
        ),
        optional_fields=("children", "infants"),
        conditional_fields=(
            ConditionalField.when_equals("ziyarat_type", ziyarat_required=True),
        ),
        question_groups=(
            QuestionGroup(("adults", "children", "infants"), "passengers"),
            QuestionGroup(("departure_city",), "departure city"),
            QuestionGroup(("departure_date", "return_date"), "travel dates"),
            QuestionGroup(("makkah_nights", "madinah_nights"), "nights"),
            QuestionGroup(
                ("makkah_hotel_category", "madinah_hotel_category"),
                "hotel category",
            ),
            QuestionGroup(("room_type",), "room type"),
            QuestionGroup(("sharing_type",), "sharing type"),
            QuestionGroup(("transport_type",), "transport"),
            QuestionGroup(("ziyarat_required", "ziyarat_type"), "ziyarat"),
        ),
        dependencies=(
            ("departure_date", "makkah_nights"),
            ("return_date", "makkah_nights"),
            ("departure_date", "madinah_nights"),
            ("return_date", "madinah_nights"),
            ("adults", "room_type"),
        ),
        allowed_tools=("calculate_custom_package",),
        completion_tool="calculate_custom_package",
    )


def test_finished_question_group_is_not_asked_again() -> None:
    decision = WorkflowEngine().decide(
        fields={
            "adults": 2,
            "departure_city": "Lahore",
            "departure_date": "2026-12-15",
            "return_date": "2026-12-28",
        },
        definition=_grouped_custom_definition(),
    )

    assert decision.action == WorkflowAction.ASK_FIELD.value
    assert decision.field_names == ("makkah_nights", "madinah_nights")
    assert decision.field_name == "makkah_nights"
    assert decision.hint == "nights"
    assert "adults" not in decision.missing_fields
    assert "children" not in decision.missing_fields
    assert "infants" not in decision.missing_fields
    assert "departure_date" not in decision.missing_fields
    assert "ziyarat_type" not in decision.missing_fields

    filled = WorkflowEngine().decide(
        fields={
            "adults": 2,
            "departure_city": "Lahore",
            "departure_date": "2026-12-15",
            "return_date": "2026-12-28",
            "makkah_nights": 7,
            "madinah_nights": 5,
        },
        definition=_grouped_custom_definition(),
    )

    assert filled.field_names == (
        "makkah_hotel_category",
        "madinah_hotel_category",
    )
    assert "makkah_nights" not in filled.field_names
    assert "madinah_nights" not in filled.missing_fields


def test_dependencies_block_a_later_group_listed_first() -> None:
    definition = WorkflowDefinition(
        workflow_id="sample.order.groups",
        lead_type="sample",
        sub_type="grouped",
        required_fields=("makkah_nights", "departure_date", "return_date"),
        question_groups=(
            QuestionGroup(("makkah_nights",), "nights"),
            QuestionGroup(("departure_date", "return_date"), "travel dates"),
        ),
        dependencies=(
            ("departure_date", "makkah_nights"),
            ("return_date", "makkah_nights"),
        ),
    )

    decision = WorkflowEngine().decide(fields={}, definition=definition)

    assert decision.field_names == ("departure_date", "return_date")
    assert decision.missing_fields[0] == "departure_date"
    assert decision.hint == "travel dates"


def test_ziyarat_type_is_missing_only_when_ziyarat_is_required() -> None:
    definition = _grouped_custom_definition()
    engine = WorkflowEngine()
    ready = {
        "adults": 2,
        "children": 0,
        "infants": 0,
        "departure_city": "Lahore",
        "departure_date": "2026-12-15",
        "return_date": "2026-12-28",
        "makkah_nights": 7,
        "madinah_nights": 5,
        "makkah_hotel_category": "4_star",
        "madinah_hotel_category": "4_star",
        "room_type": "quad",
        "sharing_type": "private",
        "transport_type": "sharing",
    }

    before = engine.decide(fields=ready, definition=definition)
    declined = engine.decide(
        fields={**ready, "ziyarat_required": False},
        definition=definition,
    )
    accepted = engine.decide(
        fields={**ready, "ziyarat_required": True},
        definition=definition,
    )

    assert before.field_names == ("ziyarat_required",)
    assert "ziyarat_type" not in before.missing_fields
    assert declined.action == WorkflowAction.CALL_TOOL.value
    assert declined.missing_fields == ()
    assert accepted.field_names == ("ziyarat_type",)
    assert accepted.missing_fields == ("ziyarat_type",)
    assert accepted.hint == "ziyarat"

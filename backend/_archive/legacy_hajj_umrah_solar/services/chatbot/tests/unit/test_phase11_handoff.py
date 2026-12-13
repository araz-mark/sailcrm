"""Phase 11: a human request stops the bot and stores a salesperson summary."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.libs.auth.permissions import get_current_user
from backend.services.chatbot.src.api.dependencies import get_handoff_service
from backend.services.chatbot.src.api.routers import router
from backend.services.chatbot.src.core.extraction.extractor import Extractor
from backend.services.chatbot.src.core.extraction.service import ExtractionService
from backend.services.chatbot.src.core.handoff.models import (
    HandoffCause,
    HandoffOutcome,
    cause_for_turn,
    next_conversation_status,
)
from backend.services.chatbot.src.core.handoff.service import HandoffService
from backend.services.chatbot.src.core.intent.classifier import IntentClassifier
from backend.services.chatbot.src.core.intent.service import IntentService
from backend.services.chatbot.src.core.llm.client import LLMClient
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.orchestration.orchestrator import Orchestrator
from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.core.understanding import UnderstandingService
from backend.services.chatbot.src.core.validation.service import ValidationService
from backend.services.chatbot.src.domain.enums import ConversationStatus
from backend.services.chatbot.src.domain.models import (
    ChatbotConversation,
    ChatbotFieldAudit,
    ChatbotQualification,
    ChatbotSummary,
    ChatbotToolExecution,
    ChatbotWorkflowExecution,
)
from backend.services.chatbot.src.domains.registry import build_registry
from backend.services.chatbot.src.domains.umrah.validation import UmrahValidator


class _Repo:
    def __init__(self, qualification: ChatbotQualification) -> None:
        self.qualification = qualification
        self.workflows: dict[tuple[str, UUID], ChatbotWorkflowExecution] = {}
        self.summaries: dict[tuple[str, UUID], ChatbotSummary] = {}
        self.audits: list[ChatbotFieldAudit] = []
        self.executions: list[ChatbotToolExecution] = []

    async def get_qualification(
        self, tenant_id: str, conversation_id: UUID
    ) -> ChatbotQualification | None:
        if (
            self.qualification.tenant_id == tenant_id
            and self.qualification.conversation_id == conversation_id
        ):
            return self.qualification
        return None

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

    async def list_tool_executions(
        self, tenant_id: str, conversation_id: UUID
    ) -> list[ChatbotToolExecution]:
        return [
            item
            for item in self.executions
            if item.tenant_id == tenant_id and item.conversation_id == conversation_id
        ]

    async def flush(self) -> None:
        return None


class _Conversations:
    def __init__(self, conversation: ChatbotConversation) -> None:
        self.conversation = conversation

    async def get_by_id(
        self, tenant_id: str, conversation_id: UUID
    ) -> ChatbotConversation | None:
        if (
            self.conversation.tenant_id == tenant_id
            and self.conversation.id == conversation_id
        ):
            return self.conversation
        return None

    async def flush(self) -> None:
        return None


class _Flags:
    def __init__(self) -> None:
        self.active: dict[tuple[str, UUID], bool] = {}

    async def set_active(
        self, tenant_id: str, whatsapp_chat_id: UUID, active: bool
    ) -> None:
        self.active[(tenant_id, whatsapp_chat_id)] = active


class _Leads:
    def __init__(self) -> None:
        self.created = 0
        self.lead_id = uuid4()

    async def ensure_lead(
        self, payload: ToolCallInput
    ) -> tuple[UUID | None, list[dict[str, Any]]]:
        if payload.lead_id is not None:
            return payload.lead_id, []
        self.created += 1
        return self.lead_id, [
            {
                "success": True,
                "tool": "create_lead",
                "data": {"lead_id": str(self.lead_id)},
            }
        ]


class _QueueTransport:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)

    async def complete_text(
        self, *, system: str, user: str, schema: dict[str, Any]
    ) -> str:
        del system, user, schema
        return self.responses.pop(0)


def _conversation() -> ChatbotConversation:
    return ChatbotConversation(
        id=uuid4(),
        tenant_id="tenant-a",
        whatsapp_chat_id=uuid4(),
        channel="whatsapp",
        phone_number="+923001234567",
        status=ConversationStatus.ACTIVE.value,
        actor_type="client",
        pricing_context="client",
    )


def _qualification(conversation: ChatbotConversation) -> ChatbotQualification:
    return ChatbotQualification(
        tenant_id=conversation.tenant_id,
        conversation_id=conversation.id,
        lead_type="umrah",
        sub_type="custom",
        fields={"adults": 2, "departure_city": "Lahore"},
        missing_fields=["children"],
        status="qualifying",
    )


def _engine(
    conversation: ChatbotConversation,
    qualification: ChatbotQualification,
    leads: _Leads,
    flags: _Flags,
) -> tuple[Orchestrator, _Repo]:
    repo = _Repo(qualification)
    memory = MemoryService(repo)  # type: ignore[arg-type]
    client = LLMClient(
        _QueueTransport(
            [
                json.dumps(
                    {
                        "lead_type": "umrah",
                        "sub_type": "custom",
                        "intent": "request_human",
                        "confidence": 0.98,
                    }
                ),
                json.dumps(
                    {
                        "intent": "request_human",
                        "extracted_fields": {},
                        "corrections": [],
                        "questions": [],
                        "user_request": None,
                        "confidence": 0.98,
                    }
                ),
            ]
        )
    )
    understanding = UnderstandingService(
        IntentService(IntentClassifier(client)),
        ExtractionService(Extractor(client)),
        ValidationService(memory, domains=[UmrahValidator()]),  # type: ignore[arg-type]
        registry=build_registry(),
    )
    handoff = HandoffService(
        _Conversations(conversation),  # type: ignore[arg-type]
        memory,
        flags,
        leads,
    )
    orchestrator = Orchestrator(
        understanding,
        build_registry(),
        memory,
        conversations=_Conversations(conversation),  # type: ignore[arg-type]
        handoff=handoff,
    )
    return orchestrator, repo


@pytest.mark.asyncio
async def test_agent_request_hands_off_with_collected_fields() -> None:
    conversation = _conversation()
    qualification = _qualification(conversation)
    leads = _Leads()
    flags = _Flags()
    orchestrator, repo = _engine(conversation, qualification, leads, flags)

    result = await orchestrator.handle_turn(
        qualification,
        message="Agent se baat karwa dein.",
    )

    summary = repo.summaries[(conversation.tenant_id, conversation.id)].summary
    assert result.action == "handoff"
    assert result.intent == "request_human"
    assert conversation.status == ConversationStatus.HUMAN_HANDOFF.value
    assert conversation.lead_id == leads.lead_id
    assert leads.created == 1
    assert (
        flags.active[(conversation.tenant_id, conversation.whatsapp_chat_id)] is False
    )
    assert summary["filled_fields"] == {"adults": 2, "departure_city": "Lahore"}
    assert summary["customer_phone"] == conversation.phone_number
    assert "adults" in summary["conversation_summary"]
    assert qualification.fields["adults"] == 2


@pytest.mark.asyncio
async def test_completed_qualification_creates_a_lead_and_stops_the_bot() -> None:
    conversation = _conversation()
    qualification = _qualification(conversation)
    qualification.missing_fields = []
    qualification.status = "complete"
    leads = _Leads()
    flags = _Flags()
    repo = _Repo(qualification)
    memory = MemoryService(repo)  # type: ignore[arg-type]
    handoff = HandoffService(
        _Conversations(conversation),  # type: ignore[arg-type]
        memory,
        flags,
        leads,
    )

    outcome = await handoff.apply(
        tenant_id=conversation.tenant_id,
        conversation_id=conversation.id,
        cause=HandoffCause.QUALIFICATION_COMPLETE,
        intent="provide_information",
        tool_result={"success": True, "tool": "calculate_custom_package", "data": {}},
    )

    assert outcome.status == ConversationStatus.COMPLETED.value
    assert outcome.chatbot_active is False
    assert leads.created == 1
    assert outcome.summary["filled_fields"]["departure_city"] == "Lahore"
    assert qualification.fields["adults"] == 2


@pytest.mark.asyncio
async def test_existing_lead_is_not_created_again() -> None:
    conversation = _conversation()
    conversation.lead_id = uuid4()
    qualification = _qualification(conversation)
    leads = _Leads()
    repo = _Repo(qualification)
    handoff = HandoffService(
        _Conversations(conversation),  # type: ignore[arg-type]
        MemoryService(repo),  # type: ignore[arg-type]
        _Flags(),
        leads,
    )

    outcome = await handoff.apply(
        tenant_id=conversation.tenant_id,
        conversation_id=conversation.id,
        cause=HandoffCause.STAFF,
    )

    assert leads.created == 0
    assert outcome.lead_id == conversation.lead_id
    assert outcome.status == ConversationStatus.HUMAN_HANDOFF.value


@pytest.mark.asyncio
async def test_resume_keeps_the_saved_qualification() -> None:
    conversation = _conversation()
    conversation.status = ConversationStatus.HUMAN_HANDOFF.value
    qualification = _qualification(conversation)
    repo = _Repo(qualification)
    workflow = ChatbotWorkflowExecution(
        tenant_id=conversation.tenant_id,
        conversation_id=conversation.id,
        workflow_id="umrah.custom",
        status="paused",
        pause_reason="request_human",
        last_action="handoff",
    )
    repo.workflows[(conversation.tenant_id, conversation.id)] = workflow
    flags = _Flags()
    handoff = HandoffService(
        _Conversations(conversation),  # type: ignore[arg-type]
        MemoryService(repo),  # type: ignore[arg-type]
        flags,
        _Leads(),
    )

    outcome = await handoff.resume(conversation.tenant_id, conversation.id)

    assert outcome.status == ConversationStatus.ACTIVE.value
    assert outcome.chatbot_active is True
    assert qualification.fields == {"adults": 2, "departure_city": "Lahore"}
    assert workflow.status == "running"
    assert workflow.pause_reason is None
    assert flags.active[(conversation.tenant_id, conversation.whatsapp_chat_id)] is True


def test_failed_completion_tool_does_not_stop_the_bot() -> None:
    assert (
        cause_for_turn(
            action="call_tool",
            intent="provide_information",
            missing_fields=(),
            tool_success=False,
            model_failed=False,
        )
        is None
    )


def test_toggle_on_resumes_and_toggle_off_hands_over() -> None:
    assert next_conversation_status(False, "active") == "human_handoff"
    assert next_conversation_status(False, "completed") == "completed"
    assert next_conversation_status(True, "human_handoff") == "active"
    assert next_conversation_status(True, "completed") == "active"
    assert next_conversation_status(True, None) is None


def test_staff_handoff_route_uses_the_caller_tenant() -> None:
    seen: dict[str, Any] = {}

    class _Stub:
        async def apply(self, **kwargs: Any) -> HandoffOutcome:
            seen.update(kwargs)
            return HandoffOutcome(
                status="human_handoff",
                lead_id=uuid4(),
                summary={},
                chatbot_active=False,
            )

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: {"tenant_id": "tenant-a"}
    app.dependency_overrides[get_handoff_service] = lambda: _Stub()
    conversation_id = uuid4()
    response = TestClient(app).post(
        f"/api/v1/chatbot/conversations/{conversation_id}/handoff"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "human_handoff"
    assert body["chatbot_active"] is False
    assert seen["tenant_id"] == "tenant-a"
    assert seen["cause"] is HandoffCause.STAFF
    assert seen["conversation_id"] == conversation_id

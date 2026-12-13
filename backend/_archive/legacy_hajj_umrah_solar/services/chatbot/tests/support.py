"""Fakes shared by the Phase 12 acceptance tests."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from backend.services.chatbot.src.core.context.service import ContextService
from backend.services.chatbot.src.core.conversation.service import ConversationService
from backend.services.chatbot.src.core.events.publisher import EventPublisher
from backend.services.chatbot.src.core.extraction.extractor import Extractor
from backend.services.chatbot.src.core.extraction.service import ExtractionService
from backend.services.chatbot.src.core.handoff.service import HandoffService
from backend.services.chatbot.src.core.intent.classifier import IntentClassifier
from backend.services.chatbot.src.core.intent.service import IntentService
from backend.services.chatbot.src.core.llm.client import LLMClient
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.orchestration.orchestrator import (
    Orchestrator,
    OrchestratorResult,
)
from backend.services.chatbot.src.core.rag.service import RagService
from backend.services.chatbot.src.core.response.generator import (
    ReplyOutcome,
    ResponseGenerator,
)
from backend.services.chatbot.src.core.tools.models import ToolCallInput
from backend.services.chatbot.src.core.tools.registry import (
    RegisteredTool,
    ToolRegistry,
)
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
from backend.services.chatbot.src.domains.flights.schemas import QUOTE_FLIGHT
from backend.services.chatbot.src.domains.flights.validation import FlightValidator
from backend.services.chatbot.src.domains.hotels.schemas import QUOTE_HOTEL
from backend.services.chatbot.src.domains.hotels.validation import HotelValidator
from backend.services.chatbot.src.domains.registry import build_registry
from backend.services.chatbot.src.domains.umrah.schemas import (
    CALCULATE_CUSTOM_PACKAGE,
    SEARCH_CATALOG_PACKAGES,
)
from backend.services.chatbot.src.domains.umrah.validation import UmrahValidator
from backend.services.chatbot.src.domains.visas.schemas import QUOTE_VISA
from backend.services.chatbot.src.domains.visas.validation import VisaValidator

PHONE = "+923001112223"
SECRET_MESSAGE = "SECRET_MESSAGE_TOKEN"


def intent_json(
    lead_type: str | None,
    sub_type: str | None,
    intent: str,
) -> str:
    """One intent classification."""
    return json.dumps(
        {
            "lead_type": lead_type,
            "sub_type": sub_type,
            "intent": intent,
            "confidence": 0.96,
        }
    )


def extraction_json(
    intent: str,
    fields: dict[str, Any] | None = None,
    *,
    corrections: list[dict[str, Any]] | None = None,
    questions: list[str] | None = None,
    question_topic: str | None = None,
) -> str:
    """One extraction result."""
    return json.dumps(
        {
            "intent": intent,
            "extracted_fields": fields or {},
            "corrections": corrections or [],
            "questions": questions or [],
            "question_topic": question_topic,
            "confidence": 0.96,
        }
    )


def language_json() -> str:
    """Roman Urdu, which is the stored default for these tests."""
    return json.dumps({"language": "roman_urdu", "switched": False})


def reply_json(text: str) -> str:
    """One customer reply."""
    return json.dumps({"reply": text})


class QueueTransport:
    """Returns scripted model text. It does not log the customer message."""

    def __init__(self) -> None:
        self.responses: list[str] = []

    async def complete_text(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
    ) -> str:
        del system, user, schema
        return self.responses.pop(0)


class MemoryRepo:
    """In-memory engine tables for one test."""

    def __init__(self) -> None:
        self.qualifications: dict[tuple[str, UUID], ChatbotQualification] = {}
        self.workflows: dict[tuple[str, UUID], ChatbotWorkflowExecution] = {}
        self.summaries: dict[tuple[str, UUID], ChatbotSummary] = {}
        self.audits: list[ChatbotFieldAudit] = []
        self.executions: list[ChatbotToolExecution] = []
        self.messages: list[Any] = []

    async def get_qualification(
        self, tenant_id: str, conversation_id: UUID
    ) -> ChatbotQualification | None:
        return self.qualifications.get((tenant_id, conversation_id))

    async def add_qualification(
        self, qualification: ChatbotQualification
    ) -> ChatbotQualification:
        self.qualifications[
            (qualification.tenant_id, qualification.conversation_id)
        ] = qualification
        return qualification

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

    async def list_recent_messages(
        self,
        tenant_id: str,
        whatsapp_chat_id: UUID,
        limit: int = 20,
    ) -> list[Any]:
        del tenant_id, whatsapp_chat_id, limit
        return list(self.messages)

    async def flush(self) -> None:
        return None


class ConversationRepo:
    """In-memory conversation rows."""

    def __init__(self) -> None:
        self.by_chat: dict[tuple[str, UUID], ChatbotConversation] = {}
        self.by_id: dict[tuple[str, UUID], ChatbotConversation] = {}

    def remember(self, conversation: ChatbotConversation) -> None:
        self.by_chat[
            (conversation.tenant_id, conversation.whatsapp_chat_id)
        ] = conversation
        self.by_id[(conversation.tenant_id, conversation.id)] = conversation

    async def get_by_whatsapp_chat(
        self, tenant_id: str, whatsapp_chat_id: UUID
    ) -> ChatbotConversation | None:
        return self.by_chat.get((tenant_id, whatsapp_chat_id))

    async def get_by_id(
        self, tenant_id: str, conversation_id: UUID
    ) -> ChatbotConversation | None:
        return self.by_id.get((tenant_id, conversation_id))

    async def add(self, conversation: ChatbotConversation) -> ChatbotConversation:
        self.remember(conversation)
        return conversation

    async def set_lead_id(
        self, tenant_id: str, conversation_id: UUID, lead_id: UUID
    ) -> ChatbotConversation:
        conversation = await self.get_by_id(tenant_id, conversation_id)
        assert conversation is not None
        conversation.lead_id = lead_id
        return conversation

    async def set_language(
        self, tenant_id: str, conversation_id: UUID, language: str
    ) -> ChatbotConversation:
        conversation = await self.get_by_id(tenant_id, conversation_id)
        assert conversation is not None
        conversation.language = language
        return conversation

    async def flush(self) -> None:
        return None


class EmptyKnowledge:
    """Knowledge search that finds nothing."""

    async def search(
        self,
        *,
        tenant_id: str,
        query: str,
        source_types: tuple[str, ...] | None = None,
        limit: int = 5,
    ) -> list[Any]:
        del tenant_id, query, source_types, limit
        return []


class Flags:
    def __init__(self) -> None:
        self.active: dict[tuple[str, UUID], bool] = {}

    async def set_active(
        self, tenant_id: str, whatsapp_chat_id: UUID, active: bool
    ) -> None:
        self.active[(tenant_id, whatsapp_chat_id)] = active


class Leads:
    def __init__(self) -> None:
        self.created = 0
        self.lead_id = uuid4()

    async def ensure_lead(
        self, payload: ToolCallInput
    ) -> tuple[UUID | None, list[dict[str, Any]]]:
        if payload.lead_id is not None:
            return payload.lead_id, []
        if not payload.lead_type:
            return None, []
        self.created += 1
        return self.lead_id, [
            {
                "success": True,
                "tool": "create_lead",
                "data": {"lead_id": str(self.lead_id)},
            },
            {
                "success": True,
                "tool": "assign_lead",
                "data": {"lead_id": str(self.lead_id)},
            },
        ]


class Harness:
    """One conversation, a scripted model, and the real turn pipeline."""

    def __init__(self, *, phone_number: str = PHONE) -> None:
        self.tenant_id = "tenant-a"
        self.phone_number = phone_number
        self.chat_id = uuid4()
        self.memory_repo = MemoryRepo()
        self.conversations = ConversationRepo()
        self.transport = QueueTransport()
        self.events = EventPublisher(remote=False)
        self.calls: list[ToolCallInput] = []
        self.next_result: dict[str, Any] = {
            "success": False,
            "data": {"error_code": "tool_failed"},
        }
        memory = MemoryService(self.memory_repo)  # type: ignore[arg-type]
        client = LLMClient(self.transport)
        self.service = ConversationService(
            self.conversations,  # type: ignore[arg-type]
            memory,
            ContextService(memory),
            events=self.events,
        )
        understanding = UnderstandingService(
            IntentService(IntentClassifier(client)),
            ExtractionService(Extractor(client)),
            ValidationService(
                memory,
                domains=[
                    UmrahValidator(),
                    FlightValidator(),
                    VisaValidator(),
                    HotelValidator(),
                ],
            ),
            registry=build_registry(),
        )
        self.flags = Flags()
        self.leads = Leads()
        handoff = HandoffService(
            self.conversations,  # type: ignore[arg-type]
            memory,
            self.flags,
            self.leads,
            events=self.events,
        )
        registry = ToolRegistry()
        for name in (
            CALCULATE_CUSTOM_PACKAGE,
            SEARCH_CATALOG_PACKAGES,
            QUOTE_FLIGHT,
            QUOTE_VISA,
            QUOTE_HOTEL,
        ):
            registry.register(
                RegisteredTool(
                    name=name,
                    input_model=ToolCallInput,
                    handler=self._tool,
                    requires_complete=True,
                )
            )
        from backend.services.chatbot.src.core.tools.executor import ToolExecutor

        self.orchestrator = Orchestrator(
            understanding,
            build_registry(),
            memory,
            executor=ToolExecutor(
                registry,
                memory,
                self.conversations,  # type: ignore[arg-type]
                self.events,
            ),
            conversations=self.conversations,  # type: ignore[arg-type]
            rag=RagService(EmptyKnowledge()),
            handoff=handoff,
            events=self.events,
        )
        self.generator = ResponseGenerator(client)
        self.memory = memory

    async def _tool(self, payload: ToolCallInput) -> dict[str, Any]:
        self.calls.append(payload)
        result = dict(self.next_result)
        result.setdefault("tool", "tool")
        return result

    def seed(
        self,
        *,
        lead_type: str | None = None,
        sub_type: str | None = None,
        fields: dict[str, Any] | None = None,
        status: str = "qualifying",
    ) -> tuple[ChatbotConversation, ChatbotQualification]:
        """Store a conversation that later turns reuse."""
        conversation = ChatbotConversation(
            id=uuid4(),
            tenant_id=self.tenant_id,
            whatsapp_chat_id=self.chat_id,
            channel="whatsapp",
            phone_number=self.phone_number,
            status=ConversationStatus.ACTIVE.value,
            actor_type="client",
            pricing_context="client",
        )
        qualification = ChatbotQualification(
            tenant_id=self.tenant_id,
            conversation_id=conversation.id,
            lead_type=lead_type,
            sub_type=sub_type,
            fields=dict(fields or {}),
            missing_fields=[],
            status=status,
        )
        self.conversations.remember(conversation)
        self.memory_repo.qualifications[
            (self.tenant_id, conversation.id)
        ] = qualification
        return conversation, qualification

    def remember_message(self, content: str) -> UUID:
        """Put one transcript row where the turn runner can read its id."""
        message_id = uuid4()
        self.memory_repo.messages.append(
            type(
                "StoredMessage",
                (),
                {
                    "id": message_id,
                    "content": content,
                    "sender_type": "customer",
                    "created_at": datetime.now(timezone.utc),
                },
            )()
        )
        return message_id

    async def speak(
        self,
        message: str,
        *,
        lead_type: str | None,
        sub_type: str | None,
        intent: str,
        fields: dict[str, Any] | None = None,
        corrections: list[dict[str, Any]] | None = None,
        questions: list[str] | None = None,
        question_topic: str | None = None,
        reply: str | None = "Theek hai.",
        compose: bool = True,
        model_failed: bool = False,
        pricing_context: str = "client",
        trace: Any = None,
    ) -> tuple[OrchestratorResult, ReplyOutcome, ChatbotQualification]:
        """Run one turn against the scripted model."""
        if model_failed:
            self.transport.responses = ["NOT JSON", "NOT JSON"]
        else:
            queued = [
                intent_json(lead_type, sub_type, intent),
                extraction_json(
                    intent,
                    fields,
                    corrections=corrections,
                    questions=questions,
                    question_topic=question_topic,
                ),
                language_json(),
            ]
            if compose and reply is not None:
                queued.append(reply_json(reply))
            self.transport.responses = queued
        context = await self.service.open_turn(
            tenant_id=self.tenant_id,
            whatsapp_chat_id=self.chat_id,
            channel="whatsapp",
            phone_number=self.phone_number,
            conversation_id=None,
        )
        qualification = await self.service.load_qualification(
            context.tenant_id,
            context.conversation_id,
        )
        result = await self.orchestrator.handle_turn(
            qualification,
            message=message,
            recent_messages=context.recent_messages,
            pricing_context=pricing_context,
            trace=trace,
        )
        outcome = await self.generator.generate(
            actor=context.actor,
            qualification=qualification,
            result=result,
            message=message,
            recent_messages=context.recent_messages,
            stored_language=context.language,
            passages=list(result.passages),
            retrieval_failed=result.retrieval_failed,
            trace=trace,
        )
        return result, outcome, qualification

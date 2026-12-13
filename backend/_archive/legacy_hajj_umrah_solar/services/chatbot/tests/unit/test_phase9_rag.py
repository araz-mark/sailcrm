"""Phase 9: knowledge comes from tenant documents. Prices stay on tools."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.dialects import postgresql

from backend.services.chatbot.src.core.actor.models import ActorContext
from backend.services.chatbot.src.core.extraction.extractor import Extractor
from backend.services.chatbot.src.core.extraction.service import ExtractionService
from backend.services.chatbot.src.core.guardrails.validator import SAFE_REPLY
from backend.services.chatbot.src.core.intent.classifier import IntentClassifier
from backend.services.chatbot.src.core.intent.service import IntentService
from backend.services.chatbot.src.core.llm.client import LLMClient
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.orchestration.orchestrator import (
    Orchestrator,
    OrchestratorResult,
)
from backend.services.chatbot.src.core.rag.models import Passage
from backend.services.chatbot.src.core.rag.retriever import Retriever
from backend.services.chatbot.src.core.rag.service import (
    POLICY_UNAVAILABLE,
    RagService,
    should_retrieve,
)
from backend.services.chatbot.src.core.response.generator import ResponseGenerator
from backend.services.chatbot.src.core.understanding import UnderstandingService
from backend.services.chatbot.src.core.validation.service import ValidationService
from backend.services.chatbot.src.domain.enums import ActorType, PricingContext
from backend.services.chatbot.src.domain.models import (
    ChatbotFieldAudit,
    ChatbotQualification,
    ChatbotSummary,
    ChatbotWorkflowExecution,
)
from backend.services.chatbot.src.domains.registry import DomainRegistry
from backend.services.chatbot.src.domains.umrah.questions.custom import NIGHTS_EXAMPLE
from backend.services.chatbot.src.domains.umrah.workflows.custom import custom_workflow
from backend.services.chatbot.src.integrations.knowledge.client import (
    lexical_search_statement,
)

_TENANT_A = "tenant-a"
_TENANT_B = "tenant-b"
_POLICY = "Cancellation is allowed up to 15 days before departure."
_OTHER_POLICY = "Tenant B keeps a different refund policy."
_OLD_PRICE = "The old brochure listed PKR 250000."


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


class _Knowledge:
    def __init__(self, passages: list[Passage]) -> None:
        self.passages = list(passages)
        self.calls: list[str] = []

    async def search(
        self,
        *,
        tenant_id: str,
        query: str,
        source_types: tuple[str, ...] | None = None,
        limit: int = 5,
    ) -> list[Passage]:
        self.calls.append(tenant_id)
        allowed = set(source_types or ())
        ranked: list[Passage] = []
        for item in self.passages:
            if item.tenant_id != tenant_id:
                continue
            if allowed and item.source_type not in allowed:
                continue
            if _score(query, item.content) <= 0:
                continue
            ranked.append(item)
        return ranked[:limit]


class _LeakyKnowledge:
    """Returns another tenant's row so the retriever must drop it."""

    async def search(
        self,
        *,
        tenant_id: str,
        query: str,
        source_types: tuple[str, ...] | None = None,
        limit: int = 5,
    ) -> list[Passage]:
        del query, source_types, limit
        return [
            Passage(
                tenant_id=_TENANT_A,
                content=_POLICY,
                source_type="policy",
            ),
            Passage(
                tenant_id=tenant_id,
                content=_OTHER_POLICY,
                source_type="policy",
            ),
        ]


class _FailingKnowledge:
    async def search(
        self,
        *,
        tenant_id: str,
        query: str,
        source_types: tuple[str, ...] | None = None,
        limit: int = 5,
    ) -> list[Passage]:
        del tenant_id, query, source_types, limit
        raise RuntimeError("knowledge down")


class _ReplyModel:
    async def complete_structured(
        self,
        system: str,
        user: str,
        schema: type,
    ) -> dict[str, Any]:
        del system
        if schema.__name__ == "LanguageDetection":
            return {"language": "english", "switched": True}
        payload = json.loads(user)
        passages = payload.get("passages") or []
        fields = payload.get("field_names") or []
        if passages:
            return {"reply": f"{passages[0]} Next: {', '.join(fields)}"}
        return {"reply": f"Next: {', '.join(fields)}"}


def _score(query: str, content: str) -> float:
    tokens = [part.casefold() for part in query.split() if len(part) > 2]
    if not tokens:
        return 0.0
    folded = content.casefold()
    hits = sum(1 for token in tokens if token in folded)
    return hits / len(tokens)


def _intent(intent: str) -> str:
    return json.dumps(
        {
            "lead_type": "umrah",
            "sub_type": "custom",
            "intent": intent,
            "confidence": 0.95,
        }
    )


def _extraction(
    intent: str,
    *,
    questions: list[str] | None = None,
    topic: str | None = None,
) -> str:
    return json.dumps(
        {
            "intent": intent,
            "extracted_fields": {},
            "corrections": [],
            "questions": questions or [],
            "question_topic": topic,
            "user_request": None,
            "confidence": 0.95,
        }
    )


def _qualification() -> ChatbotQualification:
    return ChatbotQualification(
        tenant_id=_TENANT_A,
        conversation_id=uuid4(),
        lead_type="umrah",
        sub_type="custom",
        fields={
            "adults": 2,
            "departure_city": "Lahore",
            "departure_date": "2026-12-15",
            "return_date": "2026-12-28",
        },
        missing_fields=["makkah_nights", "madinah_nights"],
        status="qualifying",
    )


def _orchestrator(
    responses: list[str],
    knowledge: _Knowledge | _FailingKnowledge,
) -> tuple[Orchestrator, ChatbotQualification]:
    repo = _Repo()
    memory = MemoryService(repo)  # type: ignore[arg-type]
    client = LLMClient(_QueueTransport(responses))
    registry = DomainRegistry()
    registry.register(custom_workflow())
    understanding = UnderstandingService(
        IntentService(IntentClassifier(client)),
        ExtractionService(Extractor(client)),
        ValidationService(memory),  # type: ignore[arg-type]
        registry=registry,
    )
    orchestrator = Orchestrator(
        understanding,
        registry,
        memory,
        rag=RagService(knowledge),
    )
    return orchestrator, _qualification()


def _actor() -> ActorContext:
    return ActorContext(
        actor_type=ActorType.CLIENT,
        actor_id=None,
        phone_number="+923001112233",
        tenant_id=_TENANT_A,
        pricing_context=PricingContext.CLIENT,
    )


def test_pricing_and_state_do_not_retrieve() -> None:
    assert should_retrieve(intent="ask_side_question", question_topic="pricing") is False
    assert should_retrieve(intent="ask_side_question", question_topic="state") is False
    assert should_retrieve(intent="ask_side_question", question_topic="knowledge") is True
    assert should_retrieve(intent="ask_side_question", question_topic=None) is False
    assert should_retrieve(intent="provide_information", question_topic=None) is False


def test_search_sql_filters_both_tables_by_tenant() -> None:
    statement = lexical_search_statement(
        tenant_id=_TENANT_B,
        query="cancellation policy",
        source_types=("policy", "faq"),
        limit=5,
    )
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "kb_chunks.tenant_id" in sql
    assert "kb_documents.tenant_id" in sql
    assert list(compiled.params.values()).count(_TENANT_B) >= 2


@pytest.mark.asyncio
async def test_retriever_drops_another_tenants_passage() -> None:
    hits = await Retriever(_LeakyKnowledge()).retrieve(
        tenant_id=_TENANT_B,
        query="policy",
        source_types=("policy",),
        limit=5,
    )
    assert [hit.content for hit in hits] == [_OTHER_POLICY]
    assert _POLICY not in [hit.content for hit in hits]


@pytest.mark.asyncio
async def test_tenant_store_does_not_return_another_tenants_document() -> None:
    knowledge = _Knowledge(
        [
            Passage(tenant_id=_TENANT_A, content=_POLICY, source_type="policy"),
            Passage(
                tenant_id=_TENANT_B,
                content=_OTHER_POLICY,
                source_type="policy",
            ),
        ]
    )
    found = await knowledge.search(
        tenant_id=_TENANT_B,
        query="refund policy",
        source_types=("policy",),
    )
    assert [item.content for item in found] == [_OTHER_POLICY]
    assert _POLICY not in [item.content for item in found]


@pytest.mark.asyncio
async def test_policy_question_uses_the_chunk_then_asks_the_same_field() -> None:
    knowledge = _Knowledge(
        [
            Passage(tenant_id=_TENANT_A, content=_POLICY, source_type="policy"),
            Passage(
                tenant_id=_TENANT_B,
                content=_OTHER_POLICY,
                source_type="policy",
            ),
        ]
    )
    orchestrator, qualification = _orchestrator(
        [
            _intent("ask_side_question"),
            _extraction(
                "ask_side_question",
                questions=["What is the cancellation policy?"],
                topic="knowledge",
            ),
            _intent("provide_information"),
            _extraction("provide_information"),
        ],
        knowledge,
    )
    original = dict(qualification.fields or {})
    policy = await orchestrator.handle_turn(
        qualification,
        message="What is the cancellation policy?",
    )
    reply = await ResponseGenerator(_ReplyModel()).generate(
        actor=_actor(),
        qualification=qualification,
        result=policy,
        message="What is the cancellation policy?",
        passages=list(policy.passages),
        retrieval_failed=policy.retrieval_failed,
    )

    assert policy.passages == (_POLICY,)
    assert _OTHER_POLICY not in policy.passages
    assert "makkah_nights" in policy.missing_fields
    assert _POLICY in reply.reply
    assert qualification.fields == original

    resumed = await orchestrator.handle_turn(
        qualification,
        message="I will share the nights next.",
    )
    follow_up = await ResponseGenerator(_ReplyModel()).generate(
        actor=_actor(),
        qualification=qualification,
        result=resumed,
        message="I will share the nights next.",
        passages=list(resumed.passages),
        retrieval_failed=resumed.retrieval_failed,
    )
    assert resumed.passages == ()
    assert resumed.field_names == ("makkah_nights", "madinah_nights")
    assert "makkah_nights" in follow_up.reply
    assert knowledge.calls == [_TENANT_A]


@pytest.mark.asyncio
async def test_incomplete_price_question_does_not_call_rag() -> None:
    knowledge = _Knowledge(
        [
            Passage(
                tenant_id=_TENANT_A,
                content=f"{_OLD_PRICE} Cancellation is allowed.",
                source_type="package_description",
            ),
        ]
    )
    orchestrator, qualification = _orchestrator(
        [
            _intent("ask_side_question"),
            _extraction(
                "ask_side_question",
                questions=["total kitna hoga"],
                topic="pricing",
            ),
        ],
        knowledge,
    )
    original = dict(qualification.fields or {})
    result = await orchestrator.handle_turn(
        qualification,
        message="total kitna hoga",
    )
    assert knowledge.calls == []
    assert result.passages == ()
    assert result.retrieval_failed is False
    assert "makkah_nights" in result.missing_fields
    assert qualification.fields == original


@pytest.mark.asyncio
async def test_document_price_is_not_quoted() -> None:
    qualification = _qualification()
    original = dict(qualification.fields or {})

    class _QuotesPrice:
        async def complete_structured(
            self,
            system: str,
            user: str,
            schema: type,
        ) -> dict[str, Any]:
            del system, user
            if schema.__name__ == "LanguageDetection":
                return {"language": "english", "switched": True}
            return {"reply": "The package total is PKR 250000."}

    outcome = await ResponseGenerator(_QuotesPrice()).generate(
        actor=_actor(),
        qualification=qualification,
        result=OrchestratorResult(
            action="clarify",
            missing_fields=("makkah_nights", "madinah_nights"),
            field_names=("makkah_nights", "madinah_nights"),
            hint="nights",
        ),
        message="What is the cancellation policy?",
        passages=[f"{_OLD_PRICE} {_POLICY}"],
    )
    assert outcome.reply == SAFE_REPLY["english"]
    assert "250000" not in outcome.reply
    assert qualification.fields == original


@pytest.mark.asyncio
async def test_retrieval_failure_says_the_policy_is_unavailable() -> None:
    orchestrator, qualification = _orchestrator(
        [
            _intent("ask_side_question"),
            _extraction(
                "ask_side_question",
                questions=["What is the cancellation policy?"],
                topic="knowledge",
            ),
        ],
        _FailingKnowledge(),
    )
    result = await orchestrator.handle_turn(
        qualification,
        message="What is the cancellation policy?",
    )
    reply = await ResponseGenerator(_ReplyModel()).generate(
        actor=_actor(),
        qualification=qualification,
        result=result,
        message="What is the cancellation policy?",
        passages=list(result.passages),
        retrieval_failed=result.retrieval_failed,
    )
    assert result.retrieval_failed is True
    assert result.passages == ()
    assert POLICY_UNAVAILABLE["english"] in reply.reply
    assert NIGHTS_EXAMPLE in reply.reply
    assert "free cancellation for everyone" not in reply.reply.casefold()

"""Phase 4: the model understands the message. Application code decides what is stored."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import pytest

from backend.services.chatbot.src.base.exceptions import LlmOutputError
from backend.services.chatbot.src.core.actor.resolver import resolve_actor
from backend.services.chatbot.src.core.context.models import (
    ConversationContext,
    TranscriptMessage,
)
from backend.services.chatbot.src.core.context.service import ContextService
from backend.services.chatbot.src.core.extraction.extractor import Extractor
from backend.services.chatbot.src.core.extraction.prompts import (
    TRANSCRIPT_LIMIT,
    build_extraction_prompt,
)
from backend.services.chatbot.src.core.extraction.service import ExtractionService
from backend.services.chatbot.src.core.intent.classifier import IntentClassifier
from backend.services.chatbot.src.core.intent.service import IntentService
from backend.services.chatbot.src.core.llm.client import LLMClient
from backend.services.chatbot.src.core.memory.service import ConversationMemory
from backend.services.chatbot.src.core.understanding import UnderstandingService
from backend.services.chatbot.src.core.validation.engine import ValidationEngine
from backend.services.chatbot.src.core.validation.models import FieldRules
from backend.services.chatbot.src.core.validation.service import ValidationService
from backend.services.chatbot.src.domain.enums import ConversationStatus, WorkflowAction
from backend.services.chatbot.src.domain.models import (
    ChatbotConversation,
    ChatbotFieldAudit,
    ChatbotQualification,
)


class _Transport:
    """Returns fixed JSON, or raw text, for each schema title."""

    def __init__(self, payloads: dict[str, str]) -> None:
        self.payloads = payloads
        self.calls: list[tuple[str, str]] = []

    async def complete_text(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
    ) -> str:
        title = str(schema.get("title") or "")
        self.calls.append((title, user))
        return self.payloads.get(title, "not json")


class _Memory:
    def __init__(self) -> None:
        self.audits: list[ChatbotFieldAudit] = []

    async def add_field_audit(self, audit: ChatbotFieldAudit) -> ChatbotFieldAudit:
        self.audits.append(audit)
        return audit

    async def flush(self) -> None:
        return None


def _qualification(**fields: Any) -> ChatbotQualification:
    return ChatbotQualification(
        tenant_id="tenant-a",
        conversation_id=uuid4(),
        fields=dict(fields),
        missing_fields=[],
        status="qualifying",
    )


def _service(
    payloads: dict[str, str]
) -> tuple[UnderstandingService, _Transport, _Memory]:
    transport = _Transport(payloads)
    client = LLMClient(transport)
    memory = _Memory()
    service = UnderstandingService(
        IntentService(IntentClassifier(client)),
        ExtractionService(Extractor(client)),
        ValidationService(memory),  # type: ignore[arg-type]
    )
    return service, transport, memory


def _intent(lead_type: str | None, sub_type: str | None, intent: str) -> str:
    return json.dumps(
        {
            "lead_type": lead_type,
            "sub_type": sub_type,
            "intent": intent,
            "confidence": 0.96,
        }
    )


@pytest.mark.asyncio
async def test_one_roman_urdu_message_fills_five_fields() -> None:
    message = (
        "Hum 2 adults aur 1 bacha hain. Lahore se 15 December ko jayenge "
        "aur 28 December ko wapas."
    )
    service, transport, memory = _service(
        {
            "IntentClassification": _intent("umrah", "custom", "provide_information"),
            "ExtractionResult": json.dumps(
                {
                    "intent": "provide_information",
                    "extracted_fields": {
                        "adults": 2,
                        "children": 1,
                        "departure_city": "Lahore",
                        "departure_date": "2026-12-15",
                        "return_date": "2026-12-28",
                    },
                    "corrections": [],
                    "questions": [],
                    "user_request": None,
                    "confidence": 0.96,
                }
            ),
        }
    )
    qualification = _qualification()
    result = await service.interpret(
        qualification,
        message=message,
        workflow_id="umrah.custom",
        missing_fields=[
            "adults",
            "children",
            "departure_city",
            "departure_date",
            "return_date",
        ],
    )

    assert qualification.fields == {
        "adults": 2,
        "children": 1,
        "departure_city": "Lahore",
        "departure_date": "2026-12-15",
        "return_date": "2026-12-28",
    }
    assert qualification.lead_type == "umrah"
    assert qualification.sub_type == "custom"
    assert result.validation.action is None
    assert {audit.field_name for audit in memory.audits} == set(qualification.fields)
    extraction_prompt = next(
        user for title, user in transport.calls if title == "ExtractionResult"
    )
    assert "Current workflow: umrah.custom" in extraction_prompt
    assert "Known fields:" in extraction_prompt
    assert "Missing fields:" in extraction_prompt
    assert message in extraction_prompt


@pytest.mark.asyncio
async def test_correction_updates_the_field_and_writes_an_audit_row() -> None:
    service, _, memory = _service(
        {
            "IntentClassification": _intent("umrah", "custom", "correct_information"),
            "ExtractionResult": json.dumps(
                {
                    "intent": "correct_information",
                    "extracted_fields": {},
                    "corrections": [
                        {"field": "children", "old_value": 1, "new_value": 3}
                    ],
                    "questions": [],
                    "user_request": None,
                    "confidence": 0.94,
                }
            ),
        }
    )
    qualification = _qualification(adults=2, children=1)
    qualification.lead_type = "umrah"
    qualification.sub_type = "custom"

    await service.interpret(
        qualification,
        message="Actually 3 children hain.",
        workflow_id="umrah.custom",
        missing_fields=["departure_city"],
    )

    assert qualification.fields["children"] == 3
    assert qualification.fields["adults"] == 2
    assert len(memory.audits) == 1
    assert memory.audits[0].field_name == "children"
    assert memory.audits[0].old_value == 1
    assert memory.audits[0].new_value == 3


@pytest.mark.asyncio
async def test_inverted_dates_are_rejected_and_not_stored() -> None:
    service, _, memory = _service(
        {
            "IntentClassification": _intent("umrah", "custom", "provide_information"),
            "ExtractionResult": json.dumps(
                {
                    "intent": "provide_information",
                    "extracted_fields": {
                        "departure_date": "2026-12-15",
                        "return_date": "2026-12-10",
                    },
                    "corrections": [],
                    "questions": [],
                    "user_request": None,
                    "confidence": 0.9,
                }
            ),
        }
    )
    qualification = _qualification()

    result = await service.interpret(
        qualification,
        message="15 December se jana hai aur 10 December ko wapas.",
        workflow_id="umrah.custom",
        missing_fields=["departure_date", "return_date"],
    )

    assert qualification.fields == {}
    assert memory.audits == []
    assert result.validation.action == WorkflowAction.CLARIFY.value
    assert {item.field for item in result.validation.clarifications} == {
        "departure_date",
        "return_date",
    }


@pytest.mark.asyncio
async def test_non_json_model_output_changes_no_field() -> None:
    service, transport, memory = _service({})
    qualification = _qualification(adults=2)
    qualification.lead_type = "umrah"

    with pytest.raises(LlmOutputError):
        await service.interpret(
            qualification,
            message="2 adults",
            workflow_id="umrah.custom",
            missing_fields=["departure_city"],
        )

    assert qualification.fields == {"adults": 2}
    assert qualification.lead_type == "umrah"
    assert memory.audits == []
    assert len(transport.calls) == 2


def test_validation_engine_normalizes_dates_counts_cities_and_enums() -> None:
    engine = ValidationEngine(
        FieldRules(
            cities={"lahore": "Lahore"},
            enum_fields={"room_type": frozenset({"sharing", "quad"})},
        )
    )
    outcome = engine.validate(
        current_fields={},
        updates={
            "departure_date": "15 December 2026",
            "adults": 0,
            "children": "1",
            "departure_city": "lahore",
            "room_type": "Sharing",
        },
    )

    assert outcome.accepted["departure_date"] == "2026-12-15"
    assert outcome.accepted["children"] == 1
    assert outcome.accepted["departure_city"] == "Lahore"
    assert outcome.accepted["room_type"] == "sharing"
    assert "adults" not in outcome.accepted
    assert any(item.field == "adults" for item in outcome.clarifications)


def test_fields_outside_the_workflow_are_dropped() -> None:
    engine = ValidationEngine(FieldRules(allowed_fields=frozenset({"adults"})))
    outcome = engine.validate(
        current_fields={},
        updates={"adults": 2, "destination": "Umrah", "month": "2023-12-01"},
    )

    assert outcome.accepted == {"adults": 2}
    assert outcome.clarifications == []


@pytest.mark.asyncio
async def test_context_exposes_lead_type_for_classification() -> None:
    conversation_id = uuid4()
    chat_id = uuid4()
    qualification = ChatbotQualification(
        tenant_id="tenant-a",
        conversation_id=conversation_id,
        lead_type="umrah",
        sub_type="custom",
        fields={"adults": 2},
        missing_fields=["departure_city"],
        status="qualifying",
    )
    conversation = ChatbotConversation(
        id=conversation_id,
        tenant_id="tenant-a",
        whatsapp_chat_id=chat_id,
        channel="whatsapp",
        phone_number="+923001234567",
        status=ConversationStatus.ACTIVE.value,
        actor_type="client",
        pricing_context="client",
    )

    class _LoadedMemory:
        async def load(
            self,
            tenant_id: str,
            loaded_conversation_id: Any,
            whatsapp_chat_id: Any,
        ) -> ConversationMemory:
            return ConversationMemory(
                qualification=qualification,
                workflow=None,
                summary=None,
                recent_messages=[],
            )

    context = await ContextService(_LoadedMemory()).load(  # type: ignore[arg-type]
        conversation,
        resolve_actor("tenant-a", "+923001234567"),
    )

    assert context.lead_type == "umrah"
    assert context.sub_type == "custom"
    assert context.qualification_fields == {"adults": 2}
    assert isinstance(context, ConversationContext)
    assert context.recent_messages == []


def test_prompt_uses_a_short_chronological_transcript() -> None:
    messages = [
        TranscriptMessage(
            message_id=uuid4(),
            content=f"message-{index}",
            sender_type="customer",
            created_at=None,
        )
        for index in range(TRANSCRIPT_LIMIT + 2)
    ]
    _system, user = build_extraction_prompt(
        workflow_id="umrah.custom",
        known_fields={"adults": 2},
        missing_fields=["departure_city"],
        message="Lahore se",
        recent_messages=messages,
    )

    assert "message-8" not in user
    assert "message-9" not in user
    assert user.index("message-7") < user.index("message-0")
    assert "Lahore se" in user


def test_prompt_lists_the_active_workflow_fields() -> None:
    _system, user = build_extraction_prompt(
        workflow_id="umrah.catalog",
        known_fields={},
        missing_fields=["adults", "departure_city"],
        message="December mein umrah",
        recent_messages=[],
        allowed_fields=frozenset({"adults", "departure_city", "departure_date"}),
    )

    assert '"adults"' in user
    assert '"departure_city"' in user
    assert '"departure_date"' in user
    assert "destination" not in user


@pytest.mark.asyncio
async def test_topic_switch_does_not_replace_the_stored_lead_type() -> None:
    service, _, memory = _service(
        {
            "IntentClassification": _intent("flight", None, "provide_information"),
            "ExtractionResult": json.dumps(
                {
                    "intent": "provide_information",
                    "extracted_fields": {"origin": "Lahore"},
                    "corrections": [],
                    "questions": [],
                    "user_request": None,
                    "confidence": 0.91,
                }
            ),
        }
    )
    qualification = _qualification(adults=2)
    qualification.lead_type = "umrah"
    qualification.sub_type = "custom"

    result = await service.interpret(
        qualification,
        message="Mujhe flight chahiye Lahore se.",
        workflow_id="umrah.custom",
        missing_fields=["departure_city"],
    )

    assert result.intent.topic_switch is True
    assert qualification.lead_type == "umrah"
    assert qualification.sub_type == "custom"
    assert qualification.fields == {"adults": 2}
    assert result.extraction.extracted_fields["origin"] == "Lahore"
    assert memory.audits == []

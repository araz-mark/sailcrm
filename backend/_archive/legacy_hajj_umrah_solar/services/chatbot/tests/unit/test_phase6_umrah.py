"""Phase 6: catalog and custom Umrah qualify through POST /turns against fake tools."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.services.chatbot.src.api.dependencies import (
    get_conversation_service,
    get_orchestrator,
    get_response_generator,
)
from backend.services.chatbot.src.api.routers import router
from backend.services.chatbot.src.core.context.service import ContextService
from backend.services.chatbot.src.core.conversation.service import ConversationService
from backend.services.chatbot.src.core.extraction.extractor import Extractor
from backend.services.chatbot.src.core.extraction.service import ExtractionService
from backend.services.chatbot.src.core.intent.classifier import IntentClassifier
from backend.services.chatbot.src.core.intent.service import IntentService
from backend.services.chatbot.src.core.llm.client import LLMClient
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.orchestration.orchestrator import Orchestrator
from backend.services.chatbot.src.core.response.generator import (
    MORE_DETAIL_PREFIX,
    ReplyOutcome,
    render_turn_reply,
)
from backend.services.chatbot.src.core.understanding import UnderstandingService
from backend.services.chatbot.src.core.validation.service import ValidationService
from backend.services.chatbot.src.domain.models import (
    ChatbotConversation,
    ChatbotFieldAudit,
    ChatbotQualification,
    ChatbotSummary,
    ChatbotWorkflowExecution,
)
from backend.services.chatbot.src.domains.registry import build_registry
from backend.services.chatbot.src.domains.umrah.questions import PACKAGE_STYLE_PROMPT
from backend.services.chatbot.src.domains.umrah.questions.catalog import (
    CATALOG_WORDING,
    HOTEL_EXAMPLE as CATALOG_HOTEL_EXAMPLE,
    PASSENGER_EXAMPLE as CATALOG_PASSENGER_EXAMPLE,
)
from backend.services.chatbot.src.domains.umrah.questions.custom import (
    CUSTOM_WORDING,
    DEPARTURE_CITY_EXAMPLE,
    HOTEL_EXAMPLE,
    NIGHTS_EXAMPLE,
    PASSENGER_EXAMPLE,
    TRAVEL_DATES_EXAMPLE,
    ZIYARAT_TYPE_EXAMPLE,
)
from backend.services.chatbot.src.domains.umrah.schemas import (
    CALCULATE_CUSTOM_PACKAGE,
    CATALOG_GROUPS,
    CUSTOM_GROUPS,
    SEARCH_CATALOG_PACKAGES,
)
from backend.services.chatbot.src.domains.umrah.validation import UmrahValidator

FIXTURE_TOTAL = 485000
FIXTURE_PACKAGES: tuple[dict[str, Any], ...] = (
    {
        "id": "pkg-fixture-makkah",
        "name": "Fixture Catalog Umrah",
        "currency": "PKR",
        "price": 320000,
    },
)


def calculate_custom_package(
    *,
    tenant_id: str,
    pricing_context: str,
    qualification: dict[str, Any],
) -> dict[str, Any]:
    """Fixture quote used by the conversational checks. Production tools call HTTP."""
    del tenant_id, qualification
    return {
        "success": True,
        "tool": CALCULATE_CUSTOM_PACKAGE,
        "data": {
            "currency": "PKR",
            "total": FIXTURE_TOTAL,
            "hotels": [],
            "visa": {},
            "transport": {},
            "pricing_context": pricing_context,
        },
    }


def search_catalog_packages(
    *,
    tenant_id: str,
    pricing_context: str,
    qualification: dict[str, Any],
) -> dict[str, Any]:
    """Fixture catalog used by the conversational checks."""
    del tenant_id, qualification
    return {
        "success": True,
        "tool": SEARCH_CATALOG_PACKAGES,
        "data": {
            "pricing_context": pricing_context,
            "packages": [dict(package) for package in FIXTURE_PACKAGES],
        },
    }


def _fixture_tools() -> dict[str, Any]:
    return {
        CALCULATE_CUSTOM_PACKAGE: calculate_custom_package,
        SEARCH_CATALOG_PACKAGES: search_catalog_packages,
    }


_TENANT = "tenant-a"
_PHONE = "+923001234567"


class _Conversations:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, UUID], ChatbotConversation] = {}

    async def get_by_whatsapp_chat(
        self,
        tenant_id: str,
        whatsapp_chat_id: UUID,
    ) -> ChatbotConversation | None:
        return self.rows.get((tenant_id, whatsapp_chat_id))

    async def add(self, conversation: ChatbotConversation) -> ChatbotConversation:
        self.rows[
            (conversation.tenant_id, conversation.whatsapp_chat_id)
        ] = conversation
        return conversation

    async def flush(self) -> None:
        return None


class _MemoryRepo:
    def __init__(self) -> None:
        self.qualifications: dict[tuple[str, UUID], ChatbotQualification] = {}
        self.workflows: dict[tuple[str, UUID], ChatbotWorkflowExecution] = {}
        self.summaries: dict[tuple[str, UUID], ChatbotSummary] = {}
        self.audits: list[ChatbotFieldAudit] = []

    async def get_qualification(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotQualification | None:
        return self.qualifications.get((tenant_id, conversation_id))

    async def add_qualification(
        self,
        qualification: ChatbotQualification,
    ) -> ChatbotQualification:
        self.qualifications[
            (qualification.tenant_id, qualification.conversation_id)
        ] = qualification
        return qualification

    async def flush(self) -> None:
        return None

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

    async def list_recent_messages(
        self,
        tenant_id: str,
        chat_id: UUID,
        *,
        limit: int = 30,
    ) -> list[Any]:
        del tenant_id, chat_id, limit
        return []

    async def list_tool_executions(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> list[Any]:
        del tenant_id, conversation_id
        return []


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


def _intent(lead_type: str | None, sub_type: str | None, intent: str) -> str:
    return json.dumps(
        {
            "lead_type": lead_type,
            "sub_type": sub_type,
            "intent": intent,
            "confidence": 0.96,
        }
    )


def _extraction(
    intent: str,
    fields: dict[str, Any] | None = None,
    questions: list[str] | None = None,
    user_request: str | None = None,
) -> str:
    return json.dumps(
        {
            "intent": intent,
            "extracted_fields": fields or {},
            "corrections": [],
            "questions": questions or [],
            "user_request": user_request,
            "confidence": 0.96,
        }
    )


def _stack(
    responses: list[str],
) -> tuple[TestClient, _MemoryRepo, ConversationService]:
    repo = _MemoryRepo()
    memory = MemoryService(repo)  # type: ignore[arg-type]
    service = ConversationService(
        _Conversations(),  # type: ignore[arg-type]
        memory,
        ContextService(memory),
    )
    client = LLMClient(_QueueTransport(responses))
    orchestrator = Orchestrator(
        UnderstandingService(
            IntentService(IntentClassifier(client)),
            ExtractionService(Extractor(client)),
            ValidationService(memory, domain=UmrahValidator()),
            registry=build_registry(),
        ),
        build_registry(),
        memory,
        tools=_fixture_tools(),
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_conversation_service] = lambda: service
    app.dependency_overrides[get_orchestrator] = lambda: orchestrator
    app.dependency_overrides[get_response_generator] = lambda: _GroundedReplies()
    return TestClient(app), repo, service


class _GroundedReplies:
    """Phase 6 checks the workflow sentence. Phase 8 tests the model reply."""

    async def generate(
        self,
        *,
        qualification: ChatbotQualification,
        result: Any,
        **kwargs: Any,
    ) -> ReplyOutcome:
        del kwargs
        return ReplyOutcome(
            reply=render_turn_reply(
                lead_type=qualification.lead_type,
                sub_type=qualification.sub_type,
                result=result,
            )
        )


def _post(client: TestClient, chat_id: UUID, message: str) -> dict[str, Any]:
    response = client.post(
        "/api/v1/chatbot/turns",
        json={
            "tenant_id": _TENANT,
            "channel": "whatsapp",
            "phone_number": _PHONE,
            "whatsapp_chat_id": str(chat_id),
            "message": message,
        },
    )
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def _qualification(repo: _MemoryRepo, conversation_id: str) -> ChatbotQualification:
    return repo.qualifications[(_TENANT, UUID(conversation_id))]


def test_question_hints_match_the_workflow_groups() -> None:
    for group in CUSTOM_GROUPS:
        hint, _example = CUSTOM_WORDING[group.fields]
        assert hint == group.hint
    for group in CATALOG_GROUPS:
        hint, _example = CATALOG_WORDING[group.fields]
        assert hint == group.hint


def test_fake_tools_echo_pricing_context_and_fixture_prices() -> None:
    package = calculate_custom_package(
        tenant_id=_TENANT,
        pricing_context="agent",
        qualification={"adults": 2},
    )
    catalog = search_catalog_packages(
        tenant_id=_TENANT,
        pricing_context="client",
        qualification={"adults": 2},
    )

    assert package["success"] is True
    assert package["data"]["pricing_context"] == "agent"
    assert package["data"]["total"] == FIXTURE_TOTAL
    assert catalog["data"]["pricing_context"] == "client"
    assert catalog["data"]["packages"] == [dict(item) for item in FIXTURE_PACKAGES]
    assert catalog["data"]["packages"][0]["price"] != FIXTURE_TOTAL


def test_umrah_rules_default_counts_fit_nights_and_copy_one_star() -> None:
    validator = UmrahValidator()
    passengers = validator.validate(
        current_fields={},
        updates={"adults": 2, "children": 1},
        sub_type="custom",
    )
    nights = validator.validate(
        current_fields={
            "departure_date": "2026-12-15",
            "return_date": "2026-12-20",
        },
        updates={"makkah_nights": 7, "madinah_nights": 5},
        sub_type="custom",
    )
    hotel = validator.validate(
        current_fields={},
        updates={"makkah_hotel_category": "4 star"},
        sub_type="custom",
    )
    enums = validator.validate(
        current_fields={},
        updates={
            "sharing_type": "Private",
            "transport_type": "none",
            "room_type": "private",
        },
        sub_type="custom",
    )

    assert passengers.accepted["adults"] == 2
    assert passengers.accepted["children"] == 1
    assert passengers.accepted["infants"] == 0
    assert "makkah_nights" not in nights.accepted
    assert "madinah_nights" not in nights.accepted
    assert any("fit" in item.reason for item in nights.clarifications)
    assert hotel.accepted["makkah_hotel_category"] == "4_star"
    assert hotel.accepted["madinah_hotel_category"] == "4_star"
    assert enums.accepted["sharing_type"] == "private"
    assert enums.accepted["transport_type"] == "none"
    assert "room_type" not in enums.accepted


def test_custom_umrah_turn_sequence_stops_before_a_premature_price() -> None:
    message = (
        "Hum 2 adults aur 1 bacha hain. Lahore se 15 December ko jayenge "
        "aur 28 December ko wapas."
    )
    client, repo, _service = _stack(
        [
            _intent("umrah", None, "provide_information"),
            _extraction("provide_information"),
            _intent("umrah", "custom", "provide_information"),
            _extraction("provide_information"),
            _intent("umrah", "custom", "provide_information"),
            _extraction(
                "provide_information",
                {
                    "adults": 2,
                    "children": 1,
                    "departure_city": "Lahore",
                    "departure_date": "2026-12-15",
                    "return_date": "2026-12-28",
                },
            ),
            _intent("umrah", "custom", "ask_side_question"),
            _extraction(
                "ask_side_question",
                {"makkah_nights": 7, "madinah_nights": 5},
                questions=["package ka total kitna hoga?"],
                user_request="calculate_custom_package",
            ),
        ]
    )
    chat_id = uuid4()

    opened = _post(client, chat_id, "December mein Umrah karna hai.")
    qualification = _qualification(repo, opened["conversation_id"])
    assert qualification.lead_type == "umrah"
    assert qualification.sub_type is None
    assert opened["reply"] == PACKAGE_STYLE_PROMPT

    custom = _post(client, chat_id, "Custom package chahiye.")
    assert qualification.sub_type == "custom"
    assert custom["reply"] == PASSENGER_EXAMPLE
    workflow = repo.workflows[(_TENANT, qualification.conversation_id)]
    assert workflow.workflow_id == "umrah.custom"

    filled = _post(client, chat_id, message)
    assert qualification.fields == {
        "adults": 2,
        "children": 1,
        "infants": 0,
        "departure_city": "Lahore",
        "departure_date": "2026-12-15",
        "return_date": "2026-12-28",
    }
    assert filled["reply"] == NIGHTS_EXAMPLE
    for asked in (PASSENGER_EXAMPLE, DEPARTURE_CITY_EXAMPLE, TRAVEL_DATES_EXAMPLE):
        assert asked not in filled["reply"]
    for name in (
        "adults",
        "children",
        "infants",
        "departure_city",
        "departure_date",
        "return_date",
    ):
        assert name not in qualification.missing_fields

    priced = _post(
        client,
        chat_id,
        "7 nights Makkah and 5 nights Madinah. Waise package ka total kitna hoga?",
    )
    assert qualification.fields["makkah_nights"] == 7
    assert qualification.fields["madinah_nights"] == 5
    assert priced["reply"] == f"{MORE_DETAIL_PREFIX} {HOTEL_EXAMPLE}"
    assert NIGHTS_EXAMPLE not in priced["reply"]
    assert str(FIXTURE_TOTAL) not in priced["reply"]


def test_declined_ziyarat_does_not_ask_for_a_type() -> None:
    client, repo, service = _stack(
        [
            _intent("umrah", "custom", "provide_information"),
            _extraction("provide_information", {"ziyarat_required": False}),
        ]
    )
    context = asyncio.run(
        service.open_turn(
            tenant_id=_TENANT,
            whatsapp_chat_id=uuid4(),
            channel="whatsapp",
            phone_number=_PHONE,
        )
    )
    qualification = repo.qualifications[(_TENANT, context.conversation_id)]
    qualification.lead_type = "umrah"
    qualification.sub_type = "custom"
    qualification.fields = {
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

    body = _post(client, context.whatsapp_chat_id, "Ziyarat nahi chahiye.")
    payload = json.loads(body["reply"])

    assert qualification.fields["ziyarat_required"] is False
    assert "ziyarat_type" not in qualification.fields
    assert "ziyarat_type" not in qualification.missing_fields
    assert ZIYARAT_TYPE_EXAMPLE not in body["reply"]
    assert payload["tool"] == "calculate_custom_package"
    assert payload["data"]["total"] == FIXTURE_TOTAL
    assert payload["data"]["pricing_context"] == "client"


def test_catalog_reply_contains_only_the_fake_package_price() -> None:
    client, repo, service = _stack(
        [
            _intent("umrah", "catalog", "provide_information"),
            _extraction("provide_information"),
        ]
    )
    context = asyncio.run(
        service.open_turn(
            tenant_id=_TENANT,
            whatsapp_chat_id=uuid4(),
            channel="whatsapp",
            phone_number=_PHONE,
        )
    )
    qualification = repo.qualifications[(_TENANT, context.conversation_id)]
    qualification.lead_type = "umrah"
    qualification.sub_type = "catalog"
    qualification.fields = {
        "adults": 2,
        "children": 1,
        "infants": 0,
        "departure_city": "Lahore",
        "departure_date": "2026-12-15",
        "return_date": "2026-12-28",
        "hotel_category": "4_star",
    }

    body = _post(client, context.whatsapp_chat_id, "Ready made package chahiye.")
    payload = json.loads(body["reply"])
    price = payload["data"]["packages"][0]["price"]

    assert payload["tool"] == "search_catalog_packages"
    assert price == FIXTURE_PACKAGES[0]["price"]
    assert str(FIXTURE_TOTAL) not in body["reply"]
    assert payload["data"]["pricing_context"] == "client"
    assert CATALOG_HOTEL_EXAMPLE not in body["reply"]


def test_catalog_opening_drops_fields_outside_the_workflow() -> None:
    client, repo, _service = _stack(
        [
            _intent("umrah", "catalog", "provide_information"),
            _extraction(
                "provide_information",
                {"destination": "Umrah", "month": "2023-12-01"},
            ),
        ]
    )
    chat_id = uuid4()

    opened = _post(client, chat_id, "Mujhay december mein umrah packages ki details chahiye")
    qualification = _qualification(repo, opened["conversation_id"])

    assert qualification.lead_type == "umrah"
    assert qualification.sub_type == "catalog"
    assert qualification.fields == {}
    assert opened["reply"] == CATALOG_PASSENGER_EXAMPLE
    assert "destination" not in opened["reply"]
    assert qualification.missing_fields == [
        "adults",
        "departure_city",
        "departure_date",
        "return_date",
        "hotel_category",
    ]

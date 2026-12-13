"""Phase 8: one guarded reply in the customer's language."""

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
from backend.services.chatbot.src.core.actor.models import ActorContext
from backend.services.chatbot.src.core.context.models import ConversationContext
from backend.services.chatbot.src.core.guardrails.policy import violations
from backend.services.chatbot.src.core.guardrails.validator import (
    CALCULATOR_APOLOGY,
    SAFE_REPLY,
)
from backend.services.chatbot.src.core.orchestration.orchestrator import (
    OrchestratorResult,
)
from backend.services.chatbot.src.core.response.generator import (
    BREAKDOWN_TOKEN_BUDGET,
    REPLY_TOKEN_BUDGET,
    ResponseGenerator,
    cap_reply,
)
from backend.services.chatbot.src.core.response.language import detect_language
from backend.services.chatbot.src.domain.enums import ActorType, PricingContext
from backend.services.chatbot.src.domain.models import ChatbotQualification

_TENANT = "tenant-a"


class _ScriptedModel:
    def __init__(self, detections: list[dict[str, Any]], reply_for: Any) -> None:
        self._detections = list(detections)
        self._reply_for = reply_for
        self.reply_calls = 0

    async def complete_structured(
        self,
        system: str,
        user: str,
        schema: type,
    ) -> dict[str, Any]:
        del system
        if schema.__name__ == "LanguageDetection":
            return self._detections.pop(0)
        self.reply_calls += 1
        return {"reply": self._reply_for(json.loads(user))}


def _actor() -> ActorContext:
    return ActorContext(
        actor_type=ActorType.CLIENT,
        actor_id=None,
        phone_number="+923001112233",
        tenant_id=_TENANT,
        pricing_context=PricingContext.CLIENT,
    )


def _qualification(**fields: Any) -> ChatbotQualification:
    return ChatbotQualification(
        tenant_id=_TENANT,
        conversation_id=uuid4(),
        lead_type="umrah",
        sub_type="custom",
        fields=dict(fields),
        missing_fields=["makkah_nights"],
        status="qualifying",
    )


def _quote_result() -> OrchestratorResult:
    return OrchestratorResult(
        action="call_tool",
        missing_fields=(),
        field_names=("makkah_nights",),
        hint="makkah nights",
        tool_result={
            "success": True,
            "tool": "calculate_custom_package",
            "data": {
                "currency": "PKR",
                "total": 485000,
                "hotels": [],
                "visa": {},
                "transport": {},
            },
        },
    )


def test_three_languages_share_the_total_and_the_next_field() -> None:
    qualification = _qualification(adults=2, departure_city="Lahore")
    original = dict(qualification.fields or {})
    replies: list[str] = []

    async def run(language: str) -> None:
        model = _ScriptedModel(
            [{"language": language, "switched": True}],
            lambda payload: (
                f"{payload['language']} total {payload['tool_result']['data']['total']} "
                f"next {payload['field_names'][0]}"
            ),
        )
        outcome = await ResponseGenerator(model).generate(
            actor=_actor(),
            qualification=qualification,
            result=_quote_result(),
            message="package ka total",
            stored_language=None,
        )
        replies.append(outcome.reply)

    for language in ("english", "urdu", "roman_urdu"):
        asyncio.run(run(language))

    assert qualification.fields == original
    for reply in replies:
        assert "485000" in reply
        assert "makkah_nights" in reply
    assert len(set(replies)) == 3


def test_invented_price_is_replaced_and_the_qualification_stays() -> None:
    qualification = _qualification(adults=2)
    original = dict(qualification.fields or {})
    model = _ScriptedModel(
        [{"language": "english", "switched": False}],
        lambda payload: "The total is PKR 999999.",
    )

    outcome = asyncio.run(
        ResponseGenerator(model).generate(
            actor=_actor(),
            qualification=qualification,
            result=_quote_result(),
            message="what is the total",
        )
    )

    assert outcome.reply == SAFE_REPLY["english"]
    assert "999999" not in outcome.reply
    assert qualification.fields == original


def test_calculator_failure_uses_the_apology_and_keeps_lead_data() -> None:
    lead_id = uuid4()
    fields = {"adults": 2, "departure_city": "Lahore"}
    qualification = _qualification(**fields)
    held = {"lead_id": lead_id, "language": None}

    class _Service:
        async def open_turn(self, **kwargs: object) -> ConversationContext:
            phone = str(kwargs["phone_number"])
            tenant_id = str(kwargs["tenant_id"])
            return ConversationContext(
                conversation_id=qualification.conversation_id,
                tenant_id=tenant_id,
                whatsapp_chat_id=kwargs["whatsapp_chat_id"],  # type: ignore[arg-type]
                phone_number=phone,
                channel=str(kwargs["channel"]),
                status="active",
                actor=_actor(),
                language=None,
            )

        async def load_qualification(
            self,
            tenant_id: str,
            conversation_id: UUID,
        ) -> ChatbotQualification:
            del tenant_id, conversation_id
            return qualification

        async def set_language(
            self,
            tenant_id: str,
            conversation_id: UUID,
            language: str,
        ) -> None:
            del tenant_id, conversation_id
            held["language"] = language

    class _Orchestrator:
        async def handle_turn(
            self, qualification: object, **kwargs: object
        ) -> OrchestratorResult:
            del qualification, kwargs
            return OrchestratorResult(
                action="call_tool",
                missing_fields=(),
                tool_result={
                    "success": False,
                    "tool": "calculate_custom_package",
                    "data": {"error_code": "calculator_unavailable"},
                },
            )

    model = _ScriptedModel(
        [{"language": "roman_urdu", "switched": False}],
        lambda payload: "PackageCalculationService returned 500.",
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_conversation_service] = lambda: _Service()
    app.dependency_overrides[get_orchestrator] = lambda: _Orchestrator()
    app.dependency_overrides[get_response_generator] = lambda: ResponseGenerator(model)
    client = TestClient(app)

    response = client.post(
        "/api/v1/chatbot/turns",
        json={
            "tenant_id": _TENANT,
            "channel": "whatsapp",
            "phone_number": "+923001112233",
            "whatsapp_chat_id": str(uuid4()),
            "message": "total kitna hoga",
        },
    )

    assert response.status_code == 200
    assert response.json()["reply"] == CALCULATOR_APOLOGY["roman_urdu"]
    assert "500" not in response.json()["reply"]
    assert qualification.fields == fields
    assert held["lead_id"] == lead_id
    assert held["language"] == "roman_urdu"
    assert model.reply_calls == 0


def test_stored_language_stays_until_the_customer_switches() -> None:
    detections = [
        {"language": "english", "switched": False},
        {"language": "urdu", "switched": False},
        {"language": "urdu", "switched": True},
    ]

    class _Model:
        async def complete_structured(
            self,
            system: str,
            user: str,
            schema: type,
        ) -> dict[str, Any]:
            del system, user, schema
            return detections.pop(0)

    async def run() -> list[str]:
        model = _Model()
        first = await detect_language(
            model, current=None, message="We are 2 adults from Lahore."
        )
        second = await detect_language(
            model, current=first.value, message="still planning the trip"
        )
        third = await detect_language(
            model, current=second.value, message="ہم دو بالغ ہیں"
        )
        return [first.value, second.value, third.value]

    assert asyncio.run(run()) == ["english", "english", "urdu"]


def test_policy_rejects_unknown_packages_and_internal_leaks() -> None:
    catalog = {
        "success": True,
        "tool": "search_catalog_packages",
        "data": {"packages": [{"name": "Fixture Catalog Umrah", "price": 320000}]},
    }
    assert violations('The "Golden Umrah" package is ready.', catalog) == (
        "package_name",
    )
    assert (
        violations('The "Fixture Catalog Umrah" package is PKR 320000.', catalog) == ()
    )
    assert "internal_detail" in violations(
        "SELECT id FROM leads WHERE tenant_id = 'a'",
        None,
    )
    assert violations("Please share the hotel category.", None) == ()


def test_reply_budget_grows_only_for_a_breakdown() -> None:
    long_reply = " ".join(["detail"] * 400)
    assert len(cap_reply(long_reply, REPLY_TOKEN_BUDGET)) <= REPLY_TOKEN_BUDGET * 4
    assert len(cap_reply(long_reply, BREAKDOWN_TOKEN_BUDGET)) > REPLY_TOKEN_BUDGET * 4

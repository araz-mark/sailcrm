"""Phase 1 shell: health payload and turn routing."""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.services.chatbot.src.api.routers import (
    get_conversation_service,
    get_orchestrator,
    router,
)
from backend.services.chatbot.src.base.exceptions import (
    ChatbotError,
    ConversationNotFoundError,
)
from backend.services.chatbot.src.core.actor.models import ActorContext
from backend.services.chatbot.src.core.context.models import ConversationContext
from backend.services.chatbot.src.core.orchestration.orchestrator import (
    OrchestratorResult,
)
from backend.services.chatbot.src.core.response.generator import (
    MODEL_FAILURE_REPLY,
    render_turn_reply,
)
from backend.services.chatbot.src.domain.enums import ActorType, PricingContext
from backend.services.chatbot.src.domain.models import ChatbotQualification
from backend.services.chatbot.src.main import (
    _STATUS_BY_TYPE,
    chatbot_exception_handler,
    health_check,
)


class _StubConversationService:
    """Returns a fixed conversation id without a database."""

    def __init__(self, conversation_id: UUID) -> None:
        self.conversation_id = conversation_id

    async def open_turn(self, **kwargs: object) -> ConversationContext:
        tenant_id = str(kwargs["tenant_id"])
        phone_number = str(kwargs["phone_number"])
        return ConversationContext(
            conversation_id=self.conversation_id,
            tenant_id=tenant_id,
            whatsapp_chat_id=kwargs["whatsapp_chat_id"],  # type: ignore[arg-type]
            phone_number=phone_number,
            channel=str(kwargs["channel"]),
            status="active",
            actor=ActorContext(
                actor_type=ActorType.CLIENT,
                actor_id=None,
                phone_number=phone_number,
                tenant_id=tenant_id,
                pricing_context=PricingContext.CLIENT,
            ),
        )

    async def load_qualification(
        self,
        tenant_id: str,
        conversation_id: UUID,
    ) -> ChatbotQualification:
        return ChatbotQualification(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            fields={},
            missing_fields=[],
            status="qualifying",
        )


class _StubOrchestrator:
    """Returns a model failure so the route renders the stub reply."""

    async def handle_turn(
        self,
        qualification: object,
        **kwargs: object,
    ) -> OrchestratorResult:
        del qualification, kwargs
        return OrchestratorResult(action=None, missing_fields=(), model_failed=True)


def _client(conversation_id: UUID | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    stored_id = conversation_id or uuid4()
    app.dependency_overrides[
        get_conversation_service
    ] = lambda: _StubConversationService(stored_id)
    app.dependency_overrides[get_orchestrator] = lambda: _StubOrchestrator()
    return TestClient(app)


def test_health_check_payload() -> None:
    assert asyncio.run(health_check()) == {"status": "healthy", "service": "chatbot"}


def test_turn_returns_the_generator_stub_reply() -> None:
    conversation_id = uuid4()
    client = _client(conversation_id)
    response = client.post(
        "/api/v1/chatbot/turns",
        json={
            "tenant_id": "tenant_123",
            "channel": "whatsapp",
            "phone_number": "+923001234567",
            "whatsapp_chat_id": str(uuid4()),
            "message": "December mein Umrah karna hai.",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == render_turn_reply(
        lead_type=None,
        sub_type=None,
        result=OrchestratorResult(action=None, missing_fields=(), model_failed=True),
    )
    assert body["reply"] == MODEL_FAILURE_REPLY
    assert body["status"] == "accepted"
    assert body["conversation_id"] == str(conversation_id)


def test_turn_requires_whatsapp_chat_id() -> None:
    client = _client()
    response = client.post(
        "/api/v1/chatbot/turns",
        json={
            "tenant_id": "tenant_123",
            "channel": "whatsapp",
            "phone_number": "+923001234567",
            "message": "Custom package chahiye.",
        },
    )

    assert response.status_code == 422


def test_turn_rejects_empty_message() -> None:
    client = _client()
    response = client.post(
        "/api/v1/chatbot/turns",
        json={
            "tenant_id": "tenant_123",
            "channel": "whatsapp",
            "phone_number": "+923001234567",
            "whatsapp_chat_id": str(uuid4()),
            "message": "",
        },
    )

    assert response.status_code == 422


def test_conversation_not_found_maps_to_404() -> None:
    app = FastAPI()
    app.add_exception_handler(ChatbotError, chatbot_exception_handler)

    @app.get("/missing")
    async def missing() -> None:
        raise ConversationNotFoundError("conv-1", tenant_id="tenant_123")

    client = TestClient(app)
    response = client.get("/missing")

    assert _STATUS_BY_TYPE[ConversationNotFoundError] == 404
    assert response.status_code == 404
    assert response.json()["error_code"] == "5001"

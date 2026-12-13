"""Unit tests for the chatbot testing turn body and upstream parsing."""

from __future__ import annotations

from uuid import uuid4

import pytest

from backend.services.chatbot_testing.src.base.exceptions import ChatbotTestingError
from backend.services.chatbot_testing.src.services.testing_service import (
    ChatbotTestingService,
    ResolvedChat,
    build_turn_body,
    parse_turn_payload,
    same_whatsapp_phone,
)


def test_turn_body_uses_the_caller_tenant_and_whatsapp_channel() -> None:
    chat_id = uuid4()
    conversation_id = uuid4()
    body = build_turn_body(
        tenant_id="tenant_a",
        phone_number="+923001234567",
        whatsapp_chat_id=chat_id,
        message="Catalog package chahiye",
        conversation_id=conversation_id,
    )
    assert body == {
        "tenant_id": "tenant_a",
        "channel": "whatsapp",
        "phone_number": "+923001234567",
        "whatsapp_chat_id": str(chat_id),
        "message": "Catalog package chahiye",
        "conversation_id": str(conversation_id),
    }


def test_parse_turn_payload_reads_the_reply() -> None:
    conversation_id = uuid4()
    parsed_id, reply, status = parse_turn_payload(
        200,
        {
            "conversation_id": str(conversation_id),
            "reply": "Catalog ya custom?",
            "status": "clarify",
        },
    )
    assert parsed_id == conversation_id
    assert reply == "Catalog ya custom?"
    assert status == "clarify"


def test_parse_turn_payload_surfaces_engine_errors() -> None:
    with pytest.raises(ChatbotTestingError) as caught:
        parse_turn_payload(422, {"error": "Structured extraction failed"})
    assert caught.value.status_code == 422
    assert caught.value.message == "Structured extraction failed"


def test_plus_prefix_matches_the_stored_whatsapp_number() -> None:
    assert same_whatsapp_phone("+923010441111", "923010441111")
    assert not same_whatsapp_phone("+923010441111", "923009998888")


@pytest.mark.asyncio
async def test_send_turn_records_both_sides_and_returns_the_reply() -> None:
    chat_id = uuid4()
    conversation_id = uuid4()
    recorded: list[tuple[str, str]] = []

    async def poster(body: dict) -> tuple[int, dict]:
        assert body["tenant_id"] == "tenant_a"
        assert body["phone_number"] == "923001234567"
        assert body["whatsapp_chat_id"] == str(chat_id)
        assert "Authorization" not in body
        return 200, {
            "conversation_id": str(conversation_id),
            "reply": "Sharing catalog packages.",
            "status": "call_tool",
        }

    class Harness(ChatbotTestingService):
        async def resolve_chat(self, **kwargs: object) -> ResolvedChat:
            assert kwargs["tenant_id"] == "tenant_a"
            return ResolvedChat(chat_id=chat_id, phone_number="923001234567")

        async def record_message(self, **kwargs: object) -> None:
            recorded.append((str(kwargs["direction"]), str(kwargs["sender_type"])))

    service = Harness("http://chatbot.test", poster=poster)
    result = await service.send_turn(
        tenant_id="tenant_a",
        phone_number="+923001234567",
        whatsapp_chat_id=chat_id,
        message="Umrah catalog",
    )
    assert result.reply == "Sharing catalog packages."
    assert result.conversation_id == conversation_id
    assert result.whatsapp_chat_id == chat_id
    assert recorded == [("INBOUND", "CUSTOMER"), ("OUTBOUND", "BOT")]

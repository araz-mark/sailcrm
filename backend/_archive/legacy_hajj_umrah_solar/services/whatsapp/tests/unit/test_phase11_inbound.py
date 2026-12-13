"""Phase 11: WhatsApp stores the inbound row, then runs one chatbot turn."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

import pytest

from backend.services.whatsapp.src.integrations.chat_toggle import (
    STATUS_UPDATE,
    WORKFLOW_RESUME,
)
from backend.services.whatsapp.src.integrations.dispatcher import (
    ChatbotTurnDispatcher,
    InboundTurn,
    schedule_chatbot_turn,
    should_invoke_chatbot,
)
from backend.services.whatsapp.src.integrations.mapper import (
    text_from_provider,
    turn_request_from_provider,
)


class _Transport:
    def __init__(self, reply: str = "Which city will you depart from?") -> None:
        self.calls: list[dict[str, Any]] = []
        self.reply = reply

    async def post_turn(self, body: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(body)
        return {"reply": self.reply, "status": "ask_field"}


class _Sender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_reply(
        self, *, tenant_id: str, phone_number: str, reply: str
    ) -> None:
        self.sent.append((tenant_id, phone_number, reply))


def _turn(**overrides: Any) -> InboundTurn:
    payload = {
        "tenant_id": "tenant-a",
        "phone_number": "+923001234567",
        "whatsapp_chat_id": uuid4(),
        "message": "December mein Umrah karna hai.",
        "master_enabled": True,
        "chat_active": True,
        "message_type": "text",
        "provider_payload": {
            "type": "message",
            "payload": {"type": "text", "text": "December mein Umrah karna hai."},
        },
    }
    payload.update(overrides)
    return InboundTurn(**payload)


@pytest.mark.asyncio
async def test_enabled_chat_sends_one_assistant_reply() -> None:
    transport = _Transport()
    sender = _Sender()
    stored: list[str] = []
    turn = _turn()
    stored.append(turn.message)

    sent = await ChatbotTurnDispatcher(transport, sender).deliver(turn)

    assert sent is True
    assert stored == [turn.message]
    assert len(transport.calls) == 1
    assert transport.calls[0]["channel"] == "whatsapp"
    assert transport.calls[0]["message"] == turn.message
    assert "payload" not in transport.calls[0]
    assert sender.sent == [(turn.tenant_id, turn.phone_number, transport.reply)]


@pytest.mark.asyncio
async def test_disabled_master_switch_stores_without_calling_the_chatbot() -> None:
    transport = _Transport()
    sender = _Sender()
    stored: list[str] = []
    turn = _turn(master_enabled=False)
    stored.append(turn.message)

    sent = await ChatbotTurnDispatcher(transport, sender).deliver(turn)

    assert sent is False
    assert stored == [turn.message]
    assert transport.calls == []
    assert sender.sent == []
    assert should_invoke_chatbot(turn) is False


@pytest.mark.asyncio
async def test_second_message_during_handoff_gets_no_model_reply() -> None:
    transport = _Transport()
    sender = _Sender()
    stored: list[str] = []
    dispatcher = ChatbotTurnDispatcher(transport, sender)
    first = _turn()
    stored.append(first.message)
    await dispatcher.deliver(first)

    second = _turn(chat_active=False, message="Agent ke baad yeh message.")
    stored.append(second.message)
    sent = await dispatcher.deliver(second)

    assert sent is False
    assert stored == [first.message, second.message]
    assert len(transport.calls) == 1
    assert len(sender.sent) == 1


@pytest.mark.asyncio
async def test_schedule_returns_before_the_model_finishes() -> None:
    release = asyncio.Event()

    async def slow_turn() -> None:
        await release.wait()

    task = schedule_chatbot_turn(slow_turn())
    assert task.done() is False
    release.set()
    await task
    assert task.done() is True


def test_gupshup_and_cloud_payloads_map_to_a_turn_request() -> None:
    chat_id = uuid4()
    gupshup = {
        "type": "message",
        "srcAddr": "923001234567",
        "payload": {"type": "text", "text": "Agent se baat karwa dein."},
    }
    cloud = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "messages": [
                                {
                                    "from": "923001234567",
                                    "type": "text",
                                    "text": {"body": "Agent se baat karwa dein."},
                                }
                            ]
                        }
                    }
                ]
            }
        ],
    }
    assert text_from_provider(gupshup) == "Agent se baat karwa dein."
    assert text_from_provider(cloud) == "Agent se baat karwa dein."
    body = turn_request_from_provider(
        gupshup,
        tenant_id="tenant-a",
        phone_number="+923001234567",
        whatsapp_chat_id=chat_id,
        message="Agent se baat karwa dein.",
    )
    assert body == {
        "tenant_id": "tenant-a",
        "channel": "whatsapp",
        "phone_number": "+923001234567",
        "whatsapp_chat_id": str(chat_id),
        "message": "Agent se baat karwa dein.",
    }


def test_toggle_sql_does_not_rewrite_qualification() -> None:
    assert "chatbot_qualification" not in STATUS_UPDATE
    assert "chatbot_qualification" not in WORKFLOW_RESUME
    assert "is_chatbot_active" not in STATUS_UPDATE

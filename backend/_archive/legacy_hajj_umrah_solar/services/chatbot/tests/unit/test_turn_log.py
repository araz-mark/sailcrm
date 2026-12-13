"""The turn journal keeps the customer line, the core steps, and the bot reply."""

from __future__ import annotations

from backend.services.chatbot.src.core.events.trace import TurnTrace
from backend.services.chatbot.src.core.events.turn_log import (
    format_turn,
    write_turn_journal,
)


def test_turn_journal_includes_the_user_message_and_bot_reply(tmp_path) -> None:
    trace = TurnTrace()
    trace.tenant_id = "ajumrah"
    trace.user_message = "Umrah package chahiye"
    trace.bot_reply = "Catalog ya custom?"
    trace.status = "clarify"
    trace.intent_detail = {"intent": "provide_information", "sub_type": None}
    trace.workflow_detail = {
        "workflow_id": "umrah",
        "action": "clarify",
        "field_names": ["sub_type"],
        "hint": "catalog or custom",
    }
    trace.llm_calls = [
        {"step": "IntentClassification", "output": {"intent": "provide_information"}}
    ]

    path = tmp_path / "chatbot_turns.log"
    write_turn_journal(trace, path)
    text = path.read_text(encoding="utf-8")

    assert "USER" in text
    assert "Umrah package chahiye" in text
    assert "BOT" in text
    assert "Catalog ya custom?" in text
    assert "INTENT" in text
    assert "provide_information" in text
    assert "WORKFLOW" in text
    assert "sub_type" in text
    assert "LLM OUTPUTS" in text
    assert "IntentClassification" in text


def test_format_turn_marks_an_empty_step() -> None:
    text = format_turn(TurnTrace())
    assert "STATE BEFORE" in text
    assert "EXTRACTION" in text

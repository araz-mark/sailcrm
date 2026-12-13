"""Handoff cause, salesperson summary, and the chat-toggle status rule."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any
from uuid import UUID

from backend.services.chatbot.src.core.intent.models import CustomerIntent
from backend.services.chatbot.src.domain.enums import ConversationStatus, WorkflowAction


class HandoffCause(str, Enum):
    """Why the bot stops answering this chat."""

    REQUEST_HUMAN = "request_human"
    QUALIFICATION_COMPLETE = "qualification_complete"
    ORCHESTRATOR = "handoff"
    STAFF = "staff"


_RESUME_FROM = frozenset(
    {
        ConversationStatus.HUMAN_HANDOFF.value,
        ConversationStatus.PAUSED.value,
        ConversationStatus.COMPLETED.value,
        ConversationStatus.CLOSED.value,
    }
)


@dataclass(frozen=True)
class HandoffOutcome:
    """Status, lead, and summary stored for a salesperson."""

    status: str
    lead_id: UUID | None
    summary: dict[str, Any]
    chatbot_active: bool


def status_for(cause: HandoffCause) -> str:
    """Qualification complete closes the bot. A person request hands the chat over."""
    if cause is HandoffCause.QUALIFICATION_COMPLETE:
        return ConversationStatus.COMPLETED.value
    return ConversationStatus.HUMAN_HANDOFF.value


def cause_for_turn(
    *,
    action: str | None,
    intent: str | None,
    missing_fields: tuple[str, ...] | list[str],
    tool_success: bool | None,
    model_failed: bool,
) -> HandoffCause | None:
    """Return why this turn should stop the bot, or none when it should continue.

    A failed completion tool does not stop the bot. The customer can retry.
    """
    if model_failed:
        return None
    if intent == CustomerIntent.REQUEST_HUMAN.value:
        return HandoffCause.REQUEST_HUMAN
    if action == WorkflowAction.HANDOFF.value:
        return HandoffCause.ORCHESTRATOR
    if action == WorkflowAction.COMPLETE.value:
        return HandoffCause.QUALIFICATION_COMPLETE
    if (
        action == WorkflowAction.CALL_TOOL.value
        and not list(missing_fields)
        and tool_success is True
    ):
        return HandoffCause.QUALIFICATION_COMPLETE
    return None


def next_conversation_status(is_active: bool, current: str | None) -> str | None:
    """Chat-header toggle. Off hands an active chat to staff. On resumes it.

    A missing conversation returns none. The qualification row is not part of
    this decision and must be left as it was stored.
    """
    if current is None:
        return None
    if is_active:
        if current in _RESUME_FROM:
            return ConversationStatus.ACTIVE.value
        return current
    if current == ConversationStatus.ACTIVE.value:
        return ConversationStatus.HUMAN_HANDOFF.value
    return current


def salesperson_summary(
    *,
    phone_number: str,
    lead_type: str | None,
    sub_type: str | None,
    filled_fields: dict[str, Any],
    missing_fields: list[Any],
    tool_results: list[dict[str, Any]],
    intent: str | None,
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Structured handoff a salesperson can use without reading the transcript."""
    previous = dict(existing or {})
    context = list(previous.get("important_context") or [])
    fields = dict(filled_fields)
    missing = [str(name) for name in missing_fields]
    return {
        "customer_phone": phone_number,
        "customer_intent": intent or previous.get("customer_intent"),
        "lead_type": lead_type,
        "sub_type": sub_type,
        "requirements": fields,
        "filled_fields": fields,
        "missing_fields": missing,
        "preferences": list(previous.get("preferences") or []),
        "open_questions": missing,
        "tool_results": list(tool_results),
        "conversation_summary": _short_summary(lead_type, sub_type, fields, missing),
        "important_context": context,
    }


def _short_summary(
    lead_type: str | None,
    sub_type: str | None,
    fields: dict[str, Any],
    missing: list[str],
) -> str:
    kind = " ".join(part for part in (sub_type, lead_type) if part) or "inquiry"
    collected = ", ".join(fields) if fields else "nothing yet"
    still = ", ".join(missing) if missing else "nothing"
    return f"{kind}. Collected {collected}. Still missing {still}."

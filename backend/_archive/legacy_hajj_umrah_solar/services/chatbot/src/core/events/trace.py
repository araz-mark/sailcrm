"""One turn's stage list. Logs omit message text, phone numbers, and documents."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

TURN_RECEIVED = "turn_received"
CONVERSATION_LOADED = "conversation_loaded"
ACTOR_RESOLVED = "actor_resolved"
MEMORY_LOADED = "memory_loaded"
INTENT_DETECTED = "intent_detected"
INFORMATION_EXTRACTED = "information_extracted"
VALIDATION_APPLIED = "validation_applied"
WORKFLOW_DECIDED = "workflow_decided"
TOOL_EXECUTED = "tool_executed"
KNOWLEDGE_RETRIEVED = "knowledge_retrieved"
REPLY_GENERATED = "reply_generated"
GUARDRAILS_CHECKED = "guardrails_checked"
TURN_PERSISTED = "turn_persisted"

TURN_STAGES = (
    TURN_RECEIVED,
    CONVERSATION_LOADED,
    ACTOR_RESOLVED,
    MEMORY_LOADED,
    INTENT_DETECTED,
    INFORMATION_EXTRACTED,
    VALIDATION_APPLIED,
    WORKFLOW_DECIDED,
    TOOL_EXECUTED,
    KNOWLEDGE_RETRIEVED,
    REPLY_GENERATED,
    GUARDRAILS_CHECKED,
    TURN_PERSISTED,
)


@dataclass
class TurnTrace:
    """Safe fields for one turn, plus the section 63.1 stages that ran."""

    conversation_id: UUID | None = None
    tenant_id: str | None = None
    message_id: UUID | None = None
    actor_type: str | None = None
    intent: str | None = None
    workflow_id: str | None = None
    validation_outcome: str | None = None
    tool_name: str | None = None
    tool_success: bool | None = None
    latency_ms: int | None = None
    stages: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.perf_counter)
    user_message: str | None = None
    bot_reply: str | None = None
    phone_number: str | None = None
    channel: str | None = None
    whatsapp_chat_id: str | None = None
    language: str | None = None
    status: str | None = None
    error: str | None = None
    before: dict[str, Any] = field(default_factory=dict)
    after: dict[str, Any] = field(default_factory=dict)
    intent_detail: dict[str, Any] = field(default_factory=dict)
    extraction_detail: dict[str, Any] = field(default_factory=dict)
    validation_detail: dict[str, Any] = field(default_factory=dict)
    workflow_detail: dict[str, Any] = field(default_factory=dict)
    tool_detail: dict[str, Any] = field(default_factory=dict)
    knowledge_detail: dict[str, Any] = field(default_factory=dict)
    llm_calls: list[dict[str, Any]] = field(default_factory=list)

    def mark(self, stage: str) -> None:
        """Record a stage once, in the order it happened."""
        if stage not in self.stages:
            self.stages.append(stage)

    def finish(self) -> None:
        """Store the elapsed time for this turn."""
        self.latency_ms = int((time.perf_counter() - self.started) * 1000)


def mark(trace: TurnTrace | None, stage: str) -> None:
    """Mark a stage when this turn is being traced."""
    if trace is not None:
        trace.mark(stage)


def log_turn(trace: TurnTrace) -> None:
    """Log the safe turn fields. Message text and phone numbers stay out."""
    logger.info(
        "chatbot.turn conversation_id=%s tenant_id=%s message_id=%s "
        "actor_type=%s intent=%s workflow_id=%s validation=%s tool=%s "
        "tool_success=%s latency_ms=%s stages=%s",
        trace.conversation_id,
        trace.tenant_id,
        trace.message_id,
        trace.actor_type,
        trace.intent,
        trace.workflow_id,
        trace.validation_outcome,
        trace.tool_name,
        trace.tool_success,
        trace.latency_ms,
        ",".join(trace.stages),
    )

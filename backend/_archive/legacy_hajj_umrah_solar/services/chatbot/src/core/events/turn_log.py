"""Readable turn journal for debugging chatbot questions and replies.

The general application log stays free of message text. This file is the
place that keeps the customer line, each core step, the model output, and
the bot reply. It is written under the repo ``logs/`` directory.
"""

from __future__ import annotations

import json
import os
import threading
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.libs.common.logging import get_logger
from backend.services.chatbot.src.core.events.trace import TurnTrace

logger = get_logger(__name__)

_LOCK = threading.Lock()
_LLM_CALLS: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "chatbot_llm_calls", default=None
)
_LOG_NAME = "chatbot_turns.log"


def begin_llm_capture() -> None:
    """Start collecting structured model outputs for the current turn."""
    _LLM_CALLS.set([])


def record_llm_output(step: str, output: dict[str, Any]) -> None:
    """Keep one structured model result when a turn is being journaled."""
    bucket = _LLM_CALLS.get()
    if bucket is None:
        return
    bucket.append({"step": step, "output": output})


def take_llm_calls() -> list[dict[str, Any]]:
    """Return the model outputs captured for this turn and stop capturing."""
    calls = list(_LLM_CALLS.get() or [])
    _LLM_CALLS.set(None)
    return calls


def turn_log_path() -> Path:
    """Path of the journal. ``CHATBOT_TURN_LOG_PATH`` overrides the default."""
    override = os.getenv("CHATBOT_TURN_LOG_PATH", "").strip()
    if override:
        return Path(override)
    return Path("logs") / _LOG_NAME


def record_turn(trace: TurnTrace) -> None:
    """Append one turn to the journal. A write failure does not fail the turn."""
    if not _enabled():
        return
    try:
        write_turn_journal(trace, turn_log_path())
    except Exception:
        logger.warning("chatbot.turn_log.write_failed")


def write_turn_journal(trace: TurnTrace, path: Path) -> None:
    """Append the formatted turn to ``path``, creating parent folders."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = format_turn(trace)
    with _LOCK:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text)


def format_turn(trace: TurnTrace) -> str:
    """Render one turn as plain text."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines = [
        "=" * 88,
        f"{stamp}  tenant={trace.tenant_id}  conversation={trace.conversation_id}",
        (
            f"channel={trace.channel}  phone={trace.phone_number}  "
            f"whatsapp_chat_id={trace.whatsapp_chat_id}"
        ),
        (
            f"status={trace.status}  language={trace.language}  "
            f"latency_ms={trace.latency_ms}"
        ),
        f"stages={', '.join(trace.stages) or '-'}",
    ]
    if trace.error:
        lines.append(f"error={trace.error}")
    lines.append(_section("USER", trace.user_message or ""))
    lines.append(_section("STATE BEFORE", trace.before))
    lines.append(_section("INTENT", trace.intent_detail))
    lines.append(_section("EXTRACTION", trace.extraction_detail))
    lines.append(_section("VALIDATION", trace.validation_detail))
    lines.append(_section("WORKFLOW", trace.workflow_detail))
    lines.append(_section("TOOL", trace.tool_detail))
    lines.append(_section("KNOWLEDGE", trace.knowledge_detail))
    lines.append(_section("STATE AFTER", trace.after))
    if trace.llm_calls:
        rendered = []
        for call in trace.llm_calls:
            step = str(call.get("step") or "llm")
            rendered.append(f"[{step}]\n{_pretty(call.get('output'))}")
        lines.append(_section("LLM OUTPUTS", "\n\n".join(rendered)))
    lines.append(_section("BOT", trace.bot_reply or ""))
    lines.append("=" * 88)
    lines.append("")
    return "\n".join(lines)


def _section(title: str, body: Any) -> str:
    if not isinstance(body, str):
        body = _pretty(body)
    return f"\n{title}\n{body}"


def _pretty(value: Any) -> str:
    if value is None or value == {} or value == []:
        return "-"
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except TypeError:
        return str(value)


def _enabled() -> bool:
    raw = os.getenv("CHATBOT_TURN_LOG", "1").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    return os.getenv("PYTEST_CURRENT_TEST") is None

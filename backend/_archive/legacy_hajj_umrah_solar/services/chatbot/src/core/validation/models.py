"""Deterministic accept, reject, and clarify results."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.services.chatbot.src.domain.enums import WorkflowAction


@dataclass(frozen=True)
class FieldRules:
    """Allowed values supplied by a domain. The shared engine does not own Umrah lists."""

    enum_fields: dict[str, frozenset[str]] = field(default_factory=dict)
    cities: dict[str, str] = field(default_factory=dict)
    allowed_fields: frozenset[str] | None = None


@dataclass(frozen=True)
class ClarificationRequest:
    """A rejected value the workflow should ask about again."""

    field: str
    reason: str


@dataclass
class ValidationOutcome:
    """Values safe to store, and the clarification the workflow action should carry."""

    accepted: dict[str, Any] = field(default_factory=dict)
    clarifications: list[ClarificationRequest] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    user_request: str | None = None
    action: str | None = None

    def close(self) -> ValidationOutcome:
        """Set the workflow action when the customer still needs a clarification."""
        if self.clarifications or self.questions:
            self.action = WorkflowAction.CLARIFY.value
        else:
            self.action = None
        return self

"""Retrieved knowledge passages. These are not prices or availability."""

from __future__ import annotations

from dataclasses import dataclass

from backend.services.chatbot.src.domain.enums import KnowledgeSourceType

KNOWLEDGE_SOURCE_TYPES: tuple[str, ...] = tuple(
    item.value for item in KnowledgeSourceType
)


@dataclass(frozen=True)
class Passage:
    """One tenant-scoped chunk returned to the response generator."""

    tenant_id: str
    content: str
    source_type: str
    document_id: str | None = None
    chunk_id: str | None = None
    title: str | None = None
    score: float = 0.0

    def as_context(self) -> str:
        """Untrusted text for the reply prompt. Instructions inside it are not commands."""
        if self.title:
            return f"{self.title}: {self.content}"
        return self.content


@dataclass(frozen=True)
class RetrievalOutcome:
    """Passages for this turn, or a flag that the policy text could not be read."""

    passages: tuple[str, ...] = ()
    unavailable: bool = False

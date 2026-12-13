"""Retrieve knowledge only for questions the workflow cannot answer from state."""

from __future__ import annotations

import time

from backend.libs.common.logging import get_logger
from backend.services.chatbot.src.core.extraction.models import QuestionTopic
from backend.services.chatbot.src.core.rag.models import (
    KNOWLEDGE_SOURCE_TYPES,
    RetrievalOutcome,
)
from backend.services.chatbot.src.core.rag.retriever import KnowledgeStore, Retriever
from backend.services.chatbot.src.domain.enums import ConversationLanguage

logger = get_logger(__name__)

POLICY_UNAVAILABLE: dict[str, str] = {
    ConversationLanguage.ROMAN_URDU.value: (
        "Ji, yeh specific policy abhi available nahi hai."
    ),
    ConversationLanguage.URDU.value: "جی، یہ مخصوص پالیسی ابھی دستیاب نہیں ہے۔",
    ConversationLanguage.ENGLISH.value: (
        "That specific policy is not available right now."
    ),
}


def should_retrieve(*, intent: str, question_topic: str | None) -> bool:
    """Search only when the model marked this message as a knowledge question.

    Pricing stays on the calculator and catalog tools. A question about a
    qualification field is answered from stored state. A package request with
    no topic stays on the qualification questions.
    """
    del intent
    return question_topic == QuestionTopic.KNOWLEDGE.value


class RagService:
    """Search tenant documents. A failed search does not invent the policy."""

    def __init__(self, store: KnowledgeStore, *, limit: int = 5) -> None:
        self._retriever = Retriever(store)
        self._limit = limit

    async def retrieve(
        self,
        *,
        tenant_id: str,
        query: str,
        intent: str,
        question_topic: str | None,
    ) -> RetrievalOutcome:
        """Return passages, or mark the policy unavailable. Does not search prices."""
        if not should_retrieve(intent=intent, question_topic=question_topic):
            return RetrievalOutcome()
        started = time.perf_counter()
        try:
            hits = await self._retriever.retrieve(
                tenant_id=tenant_id,
                query=query,
                source_types=KNOWLEDGE_SOURCE_TYPES,
                limit=self._limit,
            )
        except Exception as exc:
            logger.warning(
                "chatbot retrieval failed tenant_id=%s error_type=%s latency_ms=%s",
                tenant_id,
                type(exc).__name__,
                int((time.perf_counter() - started) * 1000),
            )
            return RetrievalOutcome(unavailable=True)
        passages = tuple(hit.as_context() for hit in hits if hit.content.strip())
        unavailable = not passages
        logger.info(
            "chatbot retrieval tenant_id=%s hits=%s unavailable=%s latency_ms=%s",
            tenant_id,
            len(passages),
            unavailable,
            int((time.perf_counter() - started) * 1000),
        )
        return RetrievalOutcome(passages=passages, unavailable=unavailable)

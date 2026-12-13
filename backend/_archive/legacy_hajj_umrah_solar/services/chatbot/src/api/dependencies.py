"""Request-scoped conversation and orchestrator dependencies."""

from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from backend.libs.common.config import get_config
from backend.libs.db.session import get_db_session
from backend.services.chatbot.src.core.context.service import ContextService
from backend.services.chatbot.src.core.conversation.repository import (
    ConversationRepository,
)
from backend.services.chatbot.src.core.conversation.service import ConversationService
from backend.services.chatbot.src.core.events.publisher import EventPublisher
from backend.services.chatbot.src.core.extraction.extractor import Extractor
from backend.services.chatbot.src.core.extraction.service import ExtractionService
from backend.services.chatbot.src.core.handoff.service import (
    CrmLeadWriter,
    HandoffService,
    SessionChatFlags,
)
from backend.services.chatbot.src.core.intent.classifier import IntentClassifier
from backend.services.chatbot.src.core.intent.service import IntentService
from backend.services.chatbot.src.core.llm.client import HttpModelTransport, LLMClient
from backend.services.chatbot.src.core.memory.repository import MemoryRepository
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.orchestration.orchestrator import Orchestrator
from backend.services.chatbot.src.core.rag.service import RagService
from backend.services.chatbot.src.core.response.generator import ResponseGenerator
from backend.services.chatbot.src.core.tools.executor import ToolExecutor
from backend.services.chatbot.src.core.tools.registry import build_production_registry
from backend.services.chatbot.src.core.understanding import UnderstandingService
from backend.services.chatbot.src.core.validation.service import ValidationService
from backend.services.chatbot.src.domains.flights.validation import FlightValidator
from backend.services.chatbot.src.domains.hotels.validation import HotelValidator
from backend.services.chatbot.src.domains.registry import build_registry
from backend.services.chatbot.src.domains.umrah.validation import UmrahValidator
from backend.services.chatbot.src.domains.visas.validation import VisaValidator
from backend.services.chatbot.src.integrations.knowledge.client import (
    SqlKnowledgeClient,
)


def get_memory_service(
    session: AsyncSession = Depends(get_db_session),
) -> MemoryService:
    """Build memory access for the current database transaction."""
    return MemoryService(MemoryRepository(session))


def get_event_publisher() -> EventPublisher:
    """In-process events, also delivered through the shared event bus."""
    return EventPublisher(remote=True)


def get_conversation_service(
    session: AsyncSession = Depends(get_db_session),
    memory: MemoryService = Depends(get_memory_service),
    events: EventPublisher = Depends(get_event_publisher),
) -> ConversationService:
    """Build the conversation service for the current database transaction."""
    return ConversationService(
        ConversationRepository(session),
        memory,
        ContextService(memory),
        events=events,
    )


def get_rag_service(
    session: AsyncSession = Depends(get_db_session),
) -> RagService:
    """Search this tenant's knowledge documents. Prices are not retrieved here."""
    return RagService(
        SqlKnowledgeClient(session),
        limit=get_config().strix_rag.retrieval_top_k,
    )


def get_orchestrator(
    memory: MemoryService = Depends(get_memory_service),
    session: AsyncSession = Depends(get_db_session),
    rag: RagService = Depends(get_rag_service),
    events: EventPublisher = Depends(get_event_publisher),
) -> Orchestrator:
    """Build the turn orchestrator with the tool executor."""
    client = LLMClient(HttpModelTransport())
    understanding = UnderstandingService(
        IntentService(IntentClassifier(client)),
        ExtractionService(Extractor(client)),
        ValidationService(
            memory,
            domains=[
                UmrahValidator(),
                FlightValidator(),
                VisaValidator(),
                HotelValidator(),
            ],
        ),
        registry=build_registry(),
    )
    conversations = ConversationRepository(session)
    handoff = HandoffService(
        conversations,
        memory,
        SessionChatFlags(session),
        CrmLeadWriter(),
        events=events,
    )
    return Orchestrator(
        understanding,
        build_registry(),
        memory,
        executor=ToolExecutor(
            build_production_registry(),
            memory,
            conversations,
            events,
        ),
        conversations=conversations,
        rag=rag,
        handoff=handoff,
        events=events,
    )


def get_handoff_service(
    memory: MemoryService = Depends(get_memory_service),
    session: AsyncSession = Depends(get_db_session),
    events: EventPublisher = Depends(get_event_publisher),
) -> HandoffService:
    """Build handoff for a staff request. It uses the same database transaction."""
    return HandoffService(
        ConversationRepository(session),
        memory,
        SessionChatFlags(session),
        CrmLeadWriter(),
        events=events,
    )


def get_response_generator() -> ResponseGenerator:
    """Build the reply generator. It does not open a database session itself."""
    return ResponseGenerator(LLMClient(HttpModelTransport()))

"""Stored values for chatbot engine state."""

from __future__ import annotations

from enum import Enum


class ConversationStatus(str, Enum):
    """Lifecycle of one chatbot conversation."""

    ACTIVE = "active"
    PAUSED = "paused"
    HUMAN_HANDOFF = "human_handoff"
    COMPLETED = "completed"
    CLOSED = "closed"


class ActorType(str, Enum):
    """Who is speaking. V1 stores client."""

    CLIENT = "client"
    AGENT = "agent"
    UNKNOWN = "unknown"


class PricingContext(str, Enum):
    """Rate policy passed to tools. V1 stores client."""

    CLIENT = "client"
    AGENT = "agent"


class ConversationLanguage(str, Enum):
    """Customer-facing language. Field names stay English."""

    ROMAN_URDU = "roman_urdu"
    URDU = "urdu"
    ENGLISH = "english"


class QualificationStatus(str, Enum):
    """Whether the current inquiry still needs fields."""

    QUALIFYING = "qualifying"
    COMPLETE = "complete"


class LeadDomain(str, Enum):
    """Top-level lead type chosen by the engine."""

    UMRAH = "umrah"
    FLIGHT = "flight"
    VISA = "visa"
    HOTEL = "hotel"


class UmrahSubType(str, Enum):
    """Umrah inquiry style."""

    CATALOG = "catalog"
    CUSTOM = "custom"


class WorkflowStatus(str, Enum):
    """Position of the current workflow execution."""

    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"


class WorkflowAction(str, Enum):
    """Last action the workflow engine chose."""

    ASK_FIELD = "ask_field"
    CALL_TOOL = "call_tool"
    CLARIFY = "clarify"
    HANDOFF = "handoff"
    COMPLETE = "complete"


class KnowledgeSourceType(str, Enum):
    """Tenant document kinds stored on ``kb_documents.source_type``.

    Live prices and availability are not knowledge. Those stay on tools.
    """

    FAQ = "faq"
    POLICY = "policy"
    VISA_GUIDANCE = "visa_guidance"
    HOTEL_DESCRIPTION = "hotel_description"
    PACKAGE_DESCRIPTION = "package_description"

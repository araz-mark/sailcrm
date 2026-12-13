"""Stable chatbot event names. Payloads stay free of message text and phone numbers."""

from __future__ import annotations

from enum import Enum


class ChatbotEvent(str, Enum):
    """Section 45 names. A queue can replace the in-process bus later."""

    CONVERSATION_STARTED = "ConversationStarted"
    MESSAGE_RECEIVED = "MessageReceived"
    INTENT_DETECTED = "IntentDetected"
    INFORMATION_EXTRACTED = "InformationExtracted"
    QUALIFICATION_UPDATED = "QualificationUpdated"
    QUALIFICATION_COMPLETED = "QualificationCompleted"
    TOOL_EXECUTION_STARTED = "ToolExecutionStarted"
    TOOL_EXECUTION_COMPLETED = "ToolExecutionCompleted"
    PACKAGE_CALCULATION_REQUESTED = "PackageCalculationRequested"
    PACKAGE_CALCULATED = "PackageCalculated"
    LEAD_CREATED = "LeadCreated"
    LEAD_ASSIGNED = "LeadAssigned"
    HUMAN_HANDOFF_REQUESTED = "HumanHandoffRequested"
    CONVERSATION_COMPLETED = "ConversationCompleted"


PACKAGE_TOOLS = frozenset(
    {
        "calculate_custom_package",
        "quote_flight",
        "quote_visa",
        "quote_hotel",
    }
)

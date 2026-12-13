"""Structured intent returned by the model."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.services.chatbot.src.domain.enums import LeadDomain, UmrahSubType


class CustomerIntent(str, Enum):
    """What the customer is doing in this message."""

    PROVIDE_INFORMATION = "provide_information"
    CORRECT_INFORMATION = "correct_information"
    ASK_SIDE_QUESTION = "ask_side_question"
    REQUEST_HUMAN = "request_human"
    SELECT_OPTION = "select_option"
    OUT_OF_SCOPE = "out_of_scope"


class IntentClassification(BaseModel):
    """Model output for lead type, subtype, and intent."""

    model_config = ConfigDict(extra="ignore", title="IntentClassification")

    lead_type: LeadDomain | None = Field(
        default=None,
        description="umrah, flight, visa, or hotel. Null when the message does not choose one.",
    )
    sub_type: str | None = Field(
        default=None,
        description="catalog or custom when the lead type is umrah. Otherwise null.",
    )
    intent: CustomerIntent = Field(..., description="What the customer is doing")
    confidence: float = Field(
        ..., ge=0, le=1, description="Model confidence from 0 to 1"
    )

    @field_validator("sub_type", mode="before")
    @classmethod
    def _empty_sub_type(cls, value: object) -> object:
        if value is None or value == "":
            return None
        allowed = {item.value for item in UmrahSubType}
        if value not in allowed:
            raise ValueError("sub_type must be catalog or custom")
        return value


class IntentResolution:
    """Classification plus the application decision to keep the current lead type."""

    def __init__(
        self, classification: IntentClassification, topic_switch: bool
    ) -> None:
        self.classification = classification
        self.topic_switch = topic_switch

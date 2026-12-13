"""Structured extraction returned by the model."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.services.chatbot.src.core.intent.models import CustomerIntent


class QuestionTopic(str, Enum):
    """What a side question is about. The model chooses this. Application code does not."""

    KNOWLEDGE = "knowledge"
    PRICING = "pricing"
    STATE = "state"


class FieldCorrection(BaseModel):
    """One stored field the customer changed in this message."""

    model_config = ConfigDict(extra="ignore")

    field: str = Field(
        ..., min_length=1, description="English qualification field name"
    )
    old_value: Any = Field(
        default=None, description="Value the model believes was stored"
    )
    new_value: Any = Field(
        default=None, description="Replacement value stated by the customer"
    )


class ExtractionResult(BaseModel):
    """Fields, corrections, and side questions from one message."""

    model_config = ConfigDict(extra="ignore", title="ExtractionResult")

    intent: CustomerIntent = Field(..., description="What the customer is doing")
    extracted_fields: dict[str, Any] = Field(
        default_factory=dict,
        description="Newly stated qualification values, English keys",
    )
    corrections: list[FieldCorrection] = Field(
        default_factory=list,
        description="Changes to values that are already stored",
    )
    questions: list[str] = Field(
        default_factory=list,
        description="Side questions that are not qualification values",
    )
    question_topic: QuestionTopic | None = Field(
        default=None,
        description=(
            "knowledge, pricing, or state when the message asks something. "
            "Null when it does not."
        ),
    )
    user_request: str | None = Field(
        default=None,
        description="Short statement of a request that is not a field value",
    )
    confidence: float = Field(
        ..., ge=0, le=1, description="Model confidence from 0 to 1"
    )

    @field_validator("question_topic", mode="before")
    @classmethod
    def _empty_topic(cls, value: object) -> object:
        if value is None or value == "":
            return None
        return value

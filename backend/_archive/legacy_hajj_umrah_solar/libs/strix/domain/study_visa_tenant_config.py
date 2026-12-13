"""
Study Visa bot domain models — qualification data, training instructions, tenant overrides.

Aligned with implementation_plan.md Phase 1 (§7.2, §8.4, §8.5) and
Phase 4 (per-country eligibility engine).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class StudyVisaTargetCountry(str, Enum):
    """Supported study-visa destination countries (Phase 1 MVP)."""

    CANADA = "Canada"
    UK = "UK"
    AUSTRALIA = "Australia"
    OTHER = "Other"


class StudyVisaEducationLevel(str, Enum):
    MATRIC = "Matric"
    O_LEVELS = "O Levels"
    INTERMEDIATE = "Intermediate"
    A_LEVELS = "A Levels"
    BACHELOR = "Bachelor"
    MASTER = "Master"
    OTHER = "Other"


class StudyVisaIntake(str, Enum):
    JANUARY = "January"
    MAY = "May"
    SEPTEMBER = "September"
    OTHER = "Other"


class EnglishTestStatus(str, Enum):
    TAKEN = "Taken"
    NOT_TAKEN = "Not taken"
    PLANNING = "Planning"


class FundingSource(str, Enum):
    SELF = "Self"
    PARENT = "Parent"
    SPONSOR = "Sponsor"
    LOAN = "Loan"
    OTHER = "Other"


class ImmigrationConversationPhase(str, Enum):
    """
    Immigration qualification phase stored in ``conversations.metadata.immigration_phase``.

    Maps to plan §2.3 states while ``conversations.current_state`` keeps coarse Strix labels
    for backward compatibility during migration.
    """

    GREETING = "greeting"
    CONTACT_CAPTURE = "contact_capture"
    RETURNING_CONFIRM = "returning_confirm"
    INTENT_DETECT = "intent_detect"
    QUALIFYING = "qualifying"
    FAQ = "faq"
    SCORING = "scoring"
    QUALIFIED = "qualified"
    NEEDS_REVIEW = "needs_review"
    DISQUALIFIED = "disqualified"
    NEXT_ACTION = "next_action"
    HANDOFF = "handoff"
    CLOSED = "closed"


class StudyVisaCollectedData(BaseModel):
    """Structured lead fields collected during the study visa qualify flow."""

    model_config = ConfigDict(extra="ignore")

    contact_name: Optional[str] = None
    contact_phone: Optional[str] = None
    contact_email: Optional[str] = None
    target_country: Optional[StudyVisaTargetCountry] = None
    current_education: Optional[StudyVisaEducationLevel] = None
    last_qualification_marks: Optional[str] = None
    desired_program: Optional[str] = None
    preferred_intake: Optional[StudyVisaIntake] = None
    age: Optional[int] = Field(default=None, ge=16, le=45)
    english_test_status: Optional[EnglishTestStatus] = None
    english_test_score: Optional[str] = None
    study_gap_years: Optional[int] = Field(default=None, ge=0, le=10)
    previous_refusal: Optional[bool] = None
    refusal_details: Optional[str] = None
    budget: Optional[str] = None
    budget_pkr: Optional[int] = Field(default=None, ge=0)
    funding_source: Optional[FundingSource] = None
    referral_source: Optional[str] = None


class MustAskQuestion(BaseModel):
    """Tenant-configured extra qualify step."""

    model_config = ConfigDict(extra="ignore")

    field_key: str
    question_text: str
    required: bool = False
    order: int = 99


class ServicePackage(BaseModel):
    """Tenant service package for pricing answers (never LLM-invented)."""

    model_config = ConfigDict(extra="ignore")

    name: str
    countries: List[str] = Field(default_factory=list)
    fee: int = Field(ge=0)
    currency: str = "PKR"
    includes: List[str] = Field(default_factory=list)
    excludes: List[str] = Field(default_factory=list)


class QualificationQuestion(BaseModel):
    """Structured lead qualification question from the study visa knowledge base."""

    model_config = ConfigDict(extra="ignore")

    field_key: str
    section: str
    order: int
    question_text: str
    field_type: Literal["string", "enum", "boolean", "number"] = "string"
    options: List[str] = Field(default_factory=list)
    required: bool = True
    conditional_on: Optional[str] = None
    conditional_value: Optional[Any] = None


class CountryFinancialRequirement(BaseModel):
    """Financial proof guidance for a study destination."""

    model_config = ConfigDict(extra="ignore")

    summary: str = ""
    amount_local: Optional[str] = None
    pkr_display: str = ""
    pkr_min: Optional[int] = Field(default=None, ge=0)
    pkr_max: Optional[int] = Field(default=None, ge=0)
    ask_prompt: str = ""


class CountryProfile(BaseModel):
    """Country-specific study visa knowledge (intakes, docs, process, budget)."""

    model_config = ConfigDict(extra="ignore")

    country_key: str
    display_name: str
    intakes: List[str] = Field(default_factory=list)
    eligibility: List[str] = Field(default_factory=list)
    documents_required: List[str] = Field(default_factory=list)
    application_process: List[str] = Field(default_factory=list)
    financial_requirement: CountryFinancialRequirement = Field(
        default_factory=CountryFinancialRequirement,
    )
    additional_info: List[str] = Field(default_factory=list)


class StudyVisaDecisionRule(BaseModel):
    """Recommendation logic based on student profile signals."""

    model_config = ConfigDict(extra="ignore")

    condition: str
    recommend_countries: List[str] = Field(default_factory=list)


class QualificationOverrides(BaseModel):
    """Tenant thresholds overriding global study visa scoring defaults."""

    model_config = ConfigDict(extra="ignore")

    minimum_budget_pkr: Optional[int] = Field(default=None, ge=0)
    minimum_age: int = 17
    maximum_age: int = 35
    auto_disqualify_on_refusal_count: int = Field(default=3, ge=1)
    auto_handoff_on_score_above: Optional[int] = Field(default=None, ge=0, le=100)


class StudyVisaTrainingInstructions(BaseModel):
    """
    Platform + tenant training instructions injected into the prompt stack.

    ``platform_*`` fields ship with the study visa playbook; tenants override via dashboard.
    """

    model_config = ConfigDict(extra="ignore")

    platform_system_rules: List[str] = Field(
        default_factory=list,
        description="Hardcoded compliance and safety rules (never overridden by tenant)",
    )
    bot_type_prompt: str = Field(
        default="",
        description="Study visa domain tone, terminology, and typical question guidance",
    )
    tenant_instructions: str = Field(
        default="",
        description="Company-specific behavior edited by tenant admin",
    )
    strategy_notes: str = Field(
        default="",
        description="Internal notes for the bot e.g. ask budget before recommending country",
    )
    must_ask_questions: List[MustAskQuestion] = Field(default_factory=list)
    countries_offered: List[str] = Field(default_factory=lambda: ["Canada", "UK", "Australia"])
    countries_not_offered: List[str] = Field(default_factory=list)
    programs_offered: List[str] = Field(
        default_factory=lambda: ["Study Permit", "Student Visa"],
    )
    compliance_disclaimer: str = Field(
        default=(
            "This information is for general guidance only and does not constitute legal advice. "
            "Visa decisions are made solely by government authorities. We cannot guarantee approval."
        ),
    )


class StudyVisaTenantConfig(BaseModel):
    """Tenant-editable study visa bot configuration (admin dashboard, Phase 1 later)."""

    model_config = ConfigDict(extra="ignore")

    bot_type: Literal["study_visa"] = "study_visa"
    is_active: bool = True
    training: StudyVisaTrainingInstructions = Field(default_factory=StudyVisaTrainingInstructions)
    service_packages: List[ServicePackage] = Field(default_factory=list)
    qualification_overrides: QualificationOverrides = Field(
        default_factory=QualificationOverrides,
    )
    required_documents: List[str] = Field(
        default_factory=list,
        description="Document checklist the tenant requires from clients",
    )
    qualification_questions: List[QualificationQuestion] = Field(
        default_factory=list,
        description="Universal lead qualification questions asked sequentially",
    )
    country_profiles: Dict[str, CountryProfile] = Field(
        default_factory=dict,
        description="Country-keyed study visa knowledge base",
    )
    decision_logic: List[StudyVisaDecisionRule] = Field(
        default_factory=list,
        description="Country recommendation rules based on student profile",
    )


class QualificationResult(BaseModel):
    """Output of the deterministic study visa scoring engine."""

    model_config = ConfigDict(extra="ignore")

    score: int = Field(ge=0, le=100)
    status: Literal["pending", "qualified", "needs_review", "disqualified"]
    reasons: List[str] = Field(default_factory=list)


# ── Phase 4 — Per-country eligibility engine ─────────────────────────────────


@dataclass
class CountryEligibilityResult:
    """
    Verdict for a single tenant-offered country evaluated against the student profile.

    ``recommended_alternative`` is True when this country was not the user's primary
    choice but passes the eligibility check — used to populate the alternatives reply.
    """

    country: str
    verdict: Literal["eligible", "borderline", "not_eligible"]
    score: int                          # 0–100; higher is better
    blocking_reasons: List[str] = field(default_factory=list)   # e.g. "Study gap 6 yrs — UK max 5"
    positive_signals: List[str] = field(default_factory=list)   # e.g. "IELTS 6.5 meets minimum"
    recommended_alternative: bool = False


@dataclass
class EligibilityReport:
    """
    Full per-country eligibility evaluation for a student profile.

    Produced by ``StudyVisaScorer.score_all_countries`` and consumed by the
    response plan builder to generate the handoff message.
    """

    primary_country: Optional[CountryEligibilityResult]
    alternatives: List[CountryEligibilityResult]   # sorted score desc; verdict != not_eligible
    overall_verdict: Literal["eligible", "borderline", "not_eligible"]

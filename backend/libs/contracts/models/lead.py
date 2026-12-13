"""Staff-facing lead records.

A lead is the mutable side of an enquiry: ``form_submissions`` holds the raw
evidence, this table holds the pipeline state staff work with.
Exactly one lead exists per submission, enforced by the unique foreign key, so
"the lead" and "the message that created it" can never drift apart.

The pipeline's vocabulary lives in ``lead_stages`` rather than a Postgres enum,
so staff can add the steps their own process uses ("Email sent", "Meeting
booked"). ``leads.stage`` stores the stage's immutable slug, which keeps every
list and filter query join-free.

``lead_sources`` is the managed catalogue of marketing sources ("Google Ads",
"Facebook ads", "SEO website", …). Like the pipeline it starts empty and staff
own it, so ``leads.source`` stores a source's immutable slug and is nullable —
an enquiry is recorded before anyone has classified where it came from.
``leads.channel`` keeps what intake already knows on its own (``website``); the
catalogue never seeds it, and it is not the same question: the channel says how
the form arrived, the source says which campaign brought the visitor.

``form_key`` and ``source_page`` are denormalised from the submission because
every list and filter in the dashboard sort or group by them; without the copy
every query would need the join, and the values are immutable anyway.

Everything below the stage is staff-edited after intake. The three milestone
timestamps (``closed_at``, ``won_at``, ``cold_lead_at``) are stamped by the
service when the state changes, never by the caller, so "when was this won"
cannot be backdated by a client.
"""

from enum import Enum as PyEnum
from typing import Any, Dict, List, Mapping

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID

from backend.libs.contracts.models.base import BaseModel


class LeadStage(PyEnum):
    """The stage slugs the platform itself writes.

    Each value is seeded as a ``lead_stages`` row by ``0006_lead_stages``:
    ``SPAM`` is set at intake when the honeypot was filled or the form was
    submitted too fast to be human (kept so the spam rate stays measurable, but
    excluded from the default list), ``NEW`` is the stage every other enquiry
    opens in, ``COLD_LEAD`` is the staff-set "not responsive" stage, and
    ``WON`` stamps ``won_at``.

    Staff own the table: they may rename, hide or delete any of these rows, so
    the code below treats the slug as a *preference* — ``StageService``
    resolves a usable stage before intake inserts.
    """

    NEW = "new"
    CONTACTED = "contacted"
    QUALIFIED = "qualified"
    WON = "won"
    LOST = "lost"
    COLD_LEAD = "cold_lead"
    SPAM = "spam"


class LeadPriority(PyEnum):
    """Triage weight, defaulted to ``MEDIUM`` so every lead sorts somewhere."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class LeadOpenStatus(PyEnum):
    """Whether the lead is still being worked.

    Separate from ``stage`` on purpose: a lead can be ``won`` and still open
    for paperwork, and ``inactive`` is what drives ``closed_at``.
    """

    ACTIVE = "active"
    INACTIVE = "inactive"


LEAD_PUBLIC_COLUMNS = """
    id, submission_id, stage, source, channel, owner, followers, form_key,
    source_page, business_name, street_address, city, postal_code, website,
    role, priority, followup_date, tags, open_status, closed_at, won_at,
    cold_lead_at, created_at, updated_at
"""


def _uuid_list(value: Any) -> List[str]:
    return [str(item) for item in (value or [])]


# Slugs that carry platform behaviour (intake, milestones, the spam filter).
# They are preferences, not protected rows: staff may hide or delete them, and
# ``StageService.resolve_stage`` falls back to the first active stage.
BUILT_IN_STAGE_SLUGS = frozenset(stage.value for stage in LeadStage)

STAGE_PUBLIC_COLUMNS = "id, slug, name, position, is_active, created_at, updated_at"

SOURCE_PUBLIC_COLUMNS = "id, slug, name, position, is_active, created_at, updated_at"


def serialize_stage(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Map a ``lead_stages`` row to the API shape."""
    return {
        "id": str(row["id"]),
        "slug": row["slug"],
        "name": row["name"],
        "position": int(row["position"]),
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def serialize_source(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Map a ``lead_sources`` row to the API shape."""
    return {
        "id": str(row["id"]),
        "slug": row["slug"],
        "name": row["name"],
        "position": int(row["position"]),
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def serialize_lead(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Map a ``leads`` row to the API shape."""
    return {
        "id": str(row["id"]),
        "submission_id": str(row["submission_id"]),
        "stage": str(row["stage"]),
        "source": row["source"],
        "owner": str(row["owner"]) if row["owner"] else None,
        "followers": _uuid_list(row["followers"]),
        "form_key": row["form_key"],
        "source_page": row["source_page"],
        "source": row["source"],
        "business_name": row["business_name"],
        "street_address": row["street_address"],
        "city": row["city"],
        "postal_code": row["postal_code"],
        "website": row["website"],
        "role": row["role"],
        "priority": str(row["priority"]),
        "followup_date": row["followup_date"],
        "tags": list(row["tags"] or []),
        "open_status": str(row["open_status"]),
        "closed_at": row["closed_at"],
        "won_at": row["won_at"],
        "cold_lead_at": row["cold_lead_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class LeadStageOption(BaseModel):
    """One step of the pipeline, in the order leads move through it.

    ``slug`` is derived from the name when the stage is created and never
    changes, because ``leads.stage`` stores it: renaming a stage edits the
    label staff see and leaves every stored lead untouched.
    """

    __tablename__ = "lead_stages"

    slug = Column(String(60), nullable=False)
    name = Column(String(80), nullable=False)
    position = Column(
        Integer,
        nullable=False,
        server_default=text("0"),
        comment="0-based order of the stage inside the pipeline.",
    )
    # Hidden stages stay on the leads already filed under them but leave the
    # dropdowns, mirroring how the Users tab deactivates rather than deletes.
    is_active = Column(
        Boolean,
        nullable=False,
        server_default=text("true"),
        comment="Hidden stages keep their leads but leave the dropdowns.",
    )

    __table_args__ = (
        UniqueConstraint("slug", name="uq_lead_stages_slug"),
        UniqueConstraint("name", name="uq_lead_stages_name"),
        CheckConstraint("btrim(name) <> ''", name="ck_lead_stages_name_not_blank"),
        CheckConstraint("position >= 0", name="ck_lead_stages_position"),
        # Ordered reads; ``id`` breaks ties so the pipeline order is stable.
        Index("ix_lead_stages_position", "position", "id"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<LeadStageOption {self.position} {self.slug}>"


class LeadSource(BaseModel):
    """One marketing source staff can file a lead under, in display order.

    "Google Ads", "Facebook ads", "SEO website" — the company's own list, so the
    table is created empty and filled from Settings → Sources. ``slug`` is
    derived from the name once and never changes, because ``leads.source``
    stores it: renaming a source edits the label and leaves stored leads alone.
    """

    __tablename__ = "lead_sources"

    slug = Column(String(60), nullable=False)
    name = Column(String(80), nullable=False)
    position = Column(
        Integer,
        nullable=False,
        server_default=text("0"),
        comment="0-based order of the source inside the dropdown.",
    )
    # Retired sources stay on the leads already filed under them but leave the
    # pickers, mirroring how a hidden stage behaves.
    is_active = Column(
        Boolean,
        nullable=False,
        server_default=text("true"),
        comment="Hidden sources keep their leads but leave the dropdowns.",
    )

    __table_args__ = (
        UniqueConstraint("slug", name="uq_lead_sources_slug"),
        UniqueConstraint("name", name="uq_lead_sources_name"),
        CheckConstraint("btrim(name) <> ''", name="ck_lead_sources_name_not_blank"),
        CheckConstraint("position >= 0", name="ck_lead_sources_position"),
        # Ordered reads; ``id`` breaks ties so the display order is stable.
        Index("ix_lead_sources_position", "position", "id"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<LeadSource {self.position} {self.slug}>"


class Lead(BaseModel):
    """The working record for one website enquiry."""

    __tablename__ = "leads"

    # ``CASCADE``: a submission and its lead are one enquiry, so deleting the
    # evidence must not leave an orphaned pipeline card behind.
    submission_id = Column(
        UUID(as_uuid=True),
        ForeignKey("form_submissions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # The stage's slug in ``lead_stages`` (see ``0006_lead_stages``). A text
    # reference instead of an id keeps the stage readable in every list query
    # and lets the filters compare without a join; ``RESTRICT`` means a stage
    # cannot disappear from under a lead.
    stage = Column(
        String(60),
        ForeignKey(
            "lead_stages.slug",
            name="fk_leads_stage_lead_stages",
            onupdate="CASCADE",
            ondelete="RESTRICT",
        ),
        nullable=False,
        default=LeadStage.NEW.value,
        server_default=text("'new'"),
    )

    # ``SET NULL`` rather than ``CASCADE``/``RESTRICT``: removing a staff
    # account must neither delete pipeline history nor block the deletion.
    owner = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Collaborators who may also read and edit this lead. Array rather than a
    # join table because the set is tiny and always read with the lead.
    followers = Column(
        ARRAY(UUID(as_uuid=True)),
        nullable=False,
        server_default=text("'{}'::uuid[]"),
    )

    # What the practice itself is called and where it is. ``page_url`` on the
    # submission says which page the enquiry came from; these say who it is.
    business_name = Column(String(200), nullable=True)
    street_address = Column(String(255), nullable=True)
    city = Column(String(120), nullable=True)
    postal_code = Column(String(20), nullable=True)
    website = Column(String(255), nullable=True)
    # The contact's job title ("GP Partner", "Practice Manager"), not a role in
    # this system.
    role = Column(String(120), nullable=True)

    priority = Column(
        Enum(
            LeadPriority,
            values_callable=lambda obj: [e.value for e in obj],
            name="lead_priority",
            native_enum=True,
        ),
        nullable=False,
        default=LeadPriority.MEDIUM,
        server_default=text("'medium'::lead_priority"),
    )
    # When staff next intend to contact them. Indexed: the "due today" view is
    # a range scan over this column.
    followup_date = Column(DateTime(timezone=True), nullable=True)
    tags = Column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))

    open_status = Column(
        Enum(
            LeadOpenStatus,
            values_callable=lambda obj: [e.value for e in obj],
            name="lead_open_status",
            native_enum=True,
        ),
        nullable=False,
        default=LeadOpenStatus.ACTIVE,
        server_default=text("'active'::lead_open_status"),
    )

    # Milestones. Written by ``SubmissionService.update_lead`` — see the module
    # docstring. ``COALESCE(..., now())`` there keeps the first occurrence.
    closed_at = Column(DateTime(timezone=True), nullable=True)
    won_at = Column(DateTime(timezone=True), nullable=True)
    cold_lead_at = Column(DateTime(timezone=True), nullable=True)

    form_key = Column(String(40), nullable=False)
    source_page = Column(String(255), nullable=False)
    # Where the enquiry came from, chosen by staff from ``lead_sources`` (see
    # ``0007_lead_sources``). Nullable on purpose: intake stores the enquiry
    # before anyone classifies it, and the catalogue deliberately starts empty
    # so the company defines its own list. ``RESTRICT`` means a source cannot
    # disappear from under a lead.
    source = Column(
        String(60),
        ForeignKey(
            "lead_sources.slug",
            name="fk_leads_source_lead_sources",
            onupdate="CASCADE",
            ondelete="RESTRICT",
        ),
        nullable=True,
        comment="Slug of a row in lead_sources; empty until staff classify the lead.",
    )
    # How the enquiry reached us, written by intake itself ("website" today).
    # An open string, not the catalogue: a new intake path must not need a
    # migration, and staff-managed sources are a separate question.
    channel = Column(
        String(40),
        nullable=False,
        server_default=text("'website'"),
    )

    __table_args__ = (
        # One lead per submission, enforced by the database.
        UniqueConstraint("submission_id", name="uq_leads_submission_id"),
        # Pipeline views page newest-first inside a stage, and the same three
        # filters the submissions list offers. All ascending, all ending in
        # (created_at, id) — see ``0001_baseline`` for why.
        Index("ix_leads_stage_created_at", "stage", "created_at", "id"),
        Index("ix_leads_source_page_created_at", "source_page", "created_at", "id"),
        Index("ix_leads_source_created_at", "source", "created_at", "id"),
        Index("ix_leads_channel_created_at", "channel", "created_at", "id"),
        Index("ix_leads_owner_created_at", "owner", "created_at", "id"),
        Index("ix_leads_priority_created_at", "priority", "created_at", "id"),
        # "Who is due a follow-up" is a range scan, not a sort.
        Index("ix_leads_followup_date", "followup_date"),
        # Array containment ("leads tagged x", "leads shared with user y") needs
        # GIN; a b-tree cannot serve it.
        Index("ix_leads_tags", "tags", postgresql_using="gin"),
        Index("ix_leads_followers", "followers", postgresql_using="gin"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Lead {self.id} {self.stage} {self.source_page}>"

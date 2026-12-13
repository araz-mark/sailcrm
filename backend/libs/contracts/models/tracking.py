"""Website tracking, attribution, and ad conversion models.

These tables record what happened on the marketing site independently of the
intake tables: a visitor may browse anonymously forever. The link to a lead is
only created when they submit a form.

Shape of the graph::

    tracking_visitors 1─* tracking_sessions 1─* tracking_page_views 1─* tracking_section_engagements
                                  │                      └─* tracking_events
                                  ├─* tracking_marketing_touches
                                  └─* tracking_consent_events (nullable)

    form_submissions 1─1 form_submission_attributions *─1 leads
    leads *─* tracking_visitors               (lead_visitor_links)
    leads *─* ad_conversion_sync_events

Only ``form_submission_attributions`` and ``lead_visitor_links`` cross into
``form_submissions`` / ``leads``. Everything else is scoped to a visitor or
session and cascades from it, which is what makes "erase this visitor" a
bounded delete.

Deletion semantics are deliberate. Submission evidence and pipeline state
already cascade into each other (``leads.submission_id``), so attribution rows
cascade with the submission and hold the lead weakly (``SET NULL``).
``ad_conversion_sync_events`` keeps its history when a lead is deleted: the row
also records what was (or was not) sent to the ad platform.

No model below declares ``updated_at`` except ``tracking_section_engagements``;
these rows are append-only facts, and section engagement is upserted while the
visitor stays on the page. All tables mirror ``0005_website_tracking``.
"""

import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from backend.libs.contracts.models.base import Base


def _uuid_pk() -> Column:
    """UUID primary key filled by Postgres, matching ``BaseModel.id``."""
    return Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


class TrackingVisitor(Base):
    """One first-party visitor id, stable across sessions and devices."""

    __tablename__ = "tracking_visitors"

    id = _uuid_pk()
    first_seen_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Heartbeat, updated by the ingestion endpoint on every accepted batch.
    # Indexed: "how many visitors did we see this week" and retention pruning
    # are both range scans on it.
    last_seen_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        Index("ix_tracking_visitors_last_seen", "last_seen_at"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<TrackingVisitor {self.id}>"


class TrackingSession(Base):
    """One browsing session of a visitor.

    ``landing_url`` is stored sanitised (no query parameters beyond the
    marketing ones the client already sends in ``tracking_marketing_touches``).
    """

    __tablename__ = "tracking_sessions"

    id = _uuid_pk()
    # CASCADE: a session has no meaning without its visitor, so erasing the
    # visitor removes the whole journey.
    visitor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_visitors.id", ondelete="CASCADE"),
        nullable=False,
    )
    started_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    last_activity_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    ended_at = Column(DateTime(timezone=True), nullable=True)

    landing_url = Column(Text, nullable=True)
    initial_referrer_url = Column(Text, nullable=True)
    device_type = Column(String(24), nullable=True)
    browser_family = Column(String(80), nullable=True)
    os_family = Column(String(80), nullable=True)

    __table_args__ = (
        Index("ix_tracking_sessions_visitor_started", "visitor_id", "started_at"),
        # Sessions per day/week; the composite above leads with visitor_id.
        Index("ix_tracking_sessions_started_at", "started_at"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<TrackingSession {self.id} visitor={self.visitor_id}>"


class TrackingMarketingTouch(Base):
    """One incoming marketing touch, including direct/organic visits.

    A session can collect several touches (a Google click, then a Meta
    retargeting click). ``form_submission_attributions`` points at the first
    and last of them, which is what the ad platforms are credited with.
    """

    __tablename__ = "tracking_marketing_touches"

    id = _uuid_pk()
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    occurred_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Always populated by the ingestion service ("direct"/"organic"/"paid"…),
    # so channel reports never have to treat NULL as a separate bucket.
    source = Column(String(80), nullable=False)
    channel = Column(String(80), nullable=False)

    utm_source = Column(String(255), nullable=True)
    utm_medium = Column(String(255), nullable=True)
    utm_campaign = Column(String(500), nullable=True)
    utm_id = Column(String(255), nullable=True)
    utm_term = Column(Text, nullable=True)
    utm_content = Column(Text, nullable=True)

    platform_campaign_id = Column(String(255), nullable=True)
    platform_adset_id = Column(String(255), nullable=True)
    platform_ad_id = Column(String(255), nullable=True)

    # Google Ads click identifiers. ``gbraid``/``wbraid`` replace ``gclid``
    # for iOS/consent-restricted traffic.
    gclid = Column(Text, nullable=True)
    gbraid = Column(Text, nullable=True)
    wbraid = Column(Text, nullable=True)
    gad_source = Column(String(80), nullable=True)
    # Meta click id plus the browser/app cookie pair used for CAPI matching.
    fbclid = Column(Text, nullable=True)
    fbp = Column(Text, nullable=True)
    fbc = Column(Text, nullable=True)

    landing_url = Column(Text, nullable=True)
    referrer_url = Column(Text, nullable=True)

    __table_args__ = (
        Index("ix_tracking_touches_session_occurred", "session_id", "occurred_at"),
        Index("ix_tracking_touches_campaign", "utm_campaign"),
        # Partial indexes: offline conversion reconciliation looks a click id
        # up directly, and most touches carry neither id.
        Index(
            "ix_tracking_touches_gclid",
            "gclid",
            postgresql_where=text("gclid IS NOT NULL"),
        ),
        Index(
            "ix_tracking_touches_fbclid",
            "fbclid",
            postgresql_where=text("fbclid IS NOT NULL"),
        ),
        # Channel/source reports filtered by a date range.
        Index("ix_tracking_touches_occurred_at", "occurred_at"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<TrackingMarketingTouch {self.id} {self.channel}>"


class TrackingPageView(Base):
    """One page view, including SPA route changes."""

    __tablename__ = "tracking_page_views"

    id = _uuid_pk()
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Path only ("/about/"), never the query string: UTMs live on the touch.
    page_path = Column(Text, nullable=False)
    page_url = Column(Text, nullable=True)
    page_title = Column(String(500), nullable=True)
    started_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    ended_at = Column(DateTime(timezone=True), nullable=True)
    # Active time excludes background tabs; both counters are client-computed
    # and clamped server-side by the check constraints in the migration.
    active_duration_ms = Column(BigInteger, nullable=False, server_default=text("0"))
    max_scroll_pct = Column(SmallInteger, nullable=False, server_default=text("0"))

    __table_args__ = (
        Index("ix_tracking_page_views_session_started", "session_id", "started_at"),
        Index("ix_tracking_page_views_path_started", "page_path", "started_at"),
        # All-pages time series and retention pruning.
        Index("ix_tracking_page_views_started_at", "started_at"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<TrackingPageView {self.id} {self.page_path}>"


class TrackingSectionEngagement(Base):
    """Aggregated time per page section, not individual scroll events.

    The unique key is what turns repeated beacons for the same section into one
    row, so this table stays small regardless of how long the visitor reads.
    """

    __tablename__ = "tracking_section_engagements"

    id = _uuid_pk()
    page_view_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_page_views.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Stable identifier from the markup (``data-section``), not a headline.
    section_key = Column(String(120), nullable=False)
    visible_duration_ms = Column(BigInteger, nullable=False, server_default=text("0"))
    active_visible_duration_ms = Column(
        BigInteger, nullable=False, server_default=text("0")
    )
    max_visibility_pct = Column(SmallInteger, nullable=False, server_default=text("0"))
    updated_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        # Also serves as the index for the page_view_id foreign key.
        UniqueConstraint("page_view_id", "section_key", name="uq_tracking_sections_page_key"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<TrackingSectionEngagement {self.page_view_id} {self.section_key}>"


class TrackingEvent(Base):
    """Allowlisted behavioural event (CTA click, calculator start, …).

    ``properties`` must never carry submitted PII; the enquirer's own fields
    are only ever in ``form_submissions``.
    """

    __tablename__ = "tracking_events"

    id = _uuid_pk()
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # SET NULL: pruning old page views must not delete the event itself.
    page_view_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_page_views.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_type = Column(String(100), nullable=False)
    element_key = Column(String(160), nullable=True)
    occurred_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    properties = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    __table_args__ = (
        Index("ix_tracking_events_session_occurred", "session_id", "occurred_at"),
        Index("ix_tracking_events_type_occurred", "event_type", "occurred_at"),
        Index("ix_tracking_events_page", "page_view_id"),
        # Cross-event volume ("all events last 7 days").
        Index("ix_tracking_events_occurred_at", "occurred_at"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<TrackingEvent {self.id} {self.event_type}>"


class TrackingConsentEvent(Base):
    """Append-only history of consent choices and later withdrawals.

    Visitor and session are nullable because a rejected consent banner cannot
    rely on the visitor id it was asked not to store.
    """

    __tablename__ = "tracking_consent_events"

    id = _uuid_pk()
    visitor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_visitors.id", ondelete="SET NULL"),
        nullable=True,
    )
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    analytics_allowed = Column(Boolean, nullable=False)
    # Personalisation is granted separately from analytics and advertising: one
    # does not imply the other, so the three need their own columns.
    personalization_allowed = Column(Boolean, nullable=False)
    ads_storage_allowed = Column(Boolean, nullable=False)
    ad_user_data_allowed = Column(Boolean, nullable=False)
    ad_personalization_allowed = Column(Boolean, nullable=False)
    # "banner", "settings_panel", "imported", …
    consent_source = Column(String(80), nullable=False)
    notice_version = Column(String(80), nullable=True)
    region_code = Column(String(20), nullable=True)
    recorded_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        Index("ix_tracking_consent_visitor_recorded", "visitor_id", "recorded_at"),
        Index("ix_tracking_consent_session", "session_id"),
        # Consent audit by period.
        Index("ix_tracking_consent_recorded", "recorded_at"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<TrackingConsentEvent {self.id} analytics={self.analytics_allowed}>"


class FormSubmissionAttribution(Base):
    """Exactly one attribution row per form submission.

    Written in the same transaction as the submission and its lead, from the
    visitor/session/page view the browser sent with the form. All the tracking
    references are nullable because a visitor may have rejected analytics
    consent, in which case there is nothing to attribute.
    """

    __tablename__ = "form_submission_attributions"

    id = _uuid_pk()
    # CASCADE + UNIQUE: the submission is the owner of this row, exactly as it
    # owns its lead.
    form_submission_id = Column(
        UUID(as_uuid=True),
        ForeignKey("form_submissions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # SET NULL: deleting a pipeline row must not delete the submission's
    # evidence or its marketing attribution.
    lead_id = Column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
    )
    visitor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_visitors.id", ondelete="SET NULL"),
        nullable=True,
    )
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    page_view_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_page_views.id", ondelete="SET NULL"),
        nullable=True,
    )
    first_touch_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_marketing_touches.id", ondelete="SET NULL"),
        nullable=True,
    )
    last_touch_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_marketing_touches.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        # Same "one per submission" rule as ``leads.submission_id``.
        UniqueConstraint(
            "form_submission_id", name="uq_form_submission_attributions_submission"
        ),
        Index("ix_form_attributions_lead", "lead_id"),
        Index("ix_form_attributions_visitor", "visitor_id"),
        Index("ix_form_attributions_session", "session_id"),
        Index("ix_form_attributions_page", "page_view_id"),
        Index("ix_form_attributions_first_touch", "first_touch_id"),
        Index("ix_form_attributions_last_touch", "last_touch_id"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<FormSubmissionAttribution {self.form_submission_id}>"


class LeadVisitorLink(Base):
    """Known lead <-> visitor association, created when a form is submitted.

    A visitor with no row here never identified themselves, which is what lets
    the dashboard report on anonymous traffic separately from leads.
    """

    __tablename__ = "lead_visitor_links"

    lead_id = Column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        primary_key=True,
    )
    visitor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_visitors.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # "form_submission", "manual", "imported", …
    link_method = Column(String(60), nullable=False)
    linked_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        # The composite primary key covers lead_id; the reverse lookup
        # ("everything this visitor did after identifying") needs this one.
        Index("ix_lead_visitor_links_visitor", "visitor_id"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<LeadVisitorLink lead={self.lead_id} visitor={self.visitor_id}>"


class AdConversionSyncEvent(Base):
    """One conversion scheduled/sent to an ad platform.

    The unique ``(platform, external_event_id)`` pair makes retries
    idempotent: the worker can re-run a batch without double-counting a
    conversion on Google Ads or Meta.
    """

    __tablename__ = "ad_conversion_sync_events"

    id = _uuid_pk()
    # All references SET NULL: delivery history outlives the lead/submission
    # it was derived from, because it is also the audit trail of what the
    # platform was told.
    lead_id = Column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
    )
    form_submission_id = Column(
        UUID(as_uuid=True),
        ForeignKey("form_submissions.id", ondelete="SET NULL"),
        nullable=True,
    )
    website_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    consent_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracking_consent_events.id", ondelete="SET NULL"),
        nullable=True,
    )

    platform = Column(String(24), nullable=False)
    event_name = Column(String(120), nullable=False)
    # Stable per-conversion id sent to the platform (its dedupe key).
    external_event_id = Column(String(200), nullable=False)
    conversion_occurred_at = Column(DateTime(timezone=True), nullable=False)
    conversion_value = Column(Numeric(14, 2), nullable=True)
    currency_code = Column(String(3), nullable=True)

    status = Column(String(20), nullable=False, server_default=text("'pending'"))
    attempt_count = Column(Integer, nullable=False, server_default=text("0"))
    last_attempted_at = Column(DateTime(timezone=True), nullable=True)
    next_attempt_at = Column(DateTime(timezone=True), nullable=True)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        UniqueConstraint(
            "platform", "external_event_id", name="uq_ad_sync_platform_event_id"
        ),
        # The retry worker's exact query: pending rows due now, oldest first.
        Index("ix_ad_sync_status_retry", "status", "next_attempt_at"),
        Index("ix_ad_sync_lead", "lead_id"),
        Index("ix_ad_sync_submission", "form_submission_id"),
        Index("ix_ad_sync_website_event", "website_event_id"),
        Index("ix_ad_sync_consent_event", "consent_event_id"),
        # Conversion reporting per platform within a date range.
        Index("ix_ad_sync_platform_occurred", "platform", "conversion_occurred_at"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<AdConversionSyncEvent {self.platform} {self.external_event_id} {self.status}>"

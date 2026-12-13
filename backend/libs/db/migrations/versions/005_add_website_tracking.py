"""Website tracking: visitors, sessions, journeys, consent, and ad conversions.

Creates the first-party analytics schema only: nothing here alters ``leads``
or ``form_submissions``. The association crosses into the intake tables
through two junctions:

* ``form_submission_attributions.form_submission_id`` -> ``form_submissions.id``
  (NOT NULL, UNIQUE, CASCADE): exactly one attribution row per submission,
  mirroring the existing one-lead-per-submission constraint.
* ``form_submission_attributions.lead_id`` -> ``leads.id`` (SET NULL): the
  pipeline row created from that submission.

``lead_visitor_links`` records the moment a visitor becomes an identified
lead; a visitor with no row there stayed anonymous.

Every table holds personal data (journey, consent, click identifiers), so each
gets the same deny-by-default RLS posture as ``leads``/``form_submissions``.

Revision ID: 0005_website_tracking
Revises: 0004_leads_source
Create Date: 2026-11-19
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005_website_tracking"
down_revision = "0004_leads_source"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
TS = sa.DateTime(timezone=True)


def id_column():
    return sa.Column(
        "id", UUID, primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )


def created_at_column():
    return sa.Column(
        "created_at", TS, nullable=False,
        server_default=sa.text("now()"),
    )


def _deny_by_default_rls(table: str) -> None:
    """Close a new public table to Supabase's ``anon``/``authenticated`` roles.

    Same posture as ``0002_form_submissions``: RLS on, no policy for the public
    roles (the API connects as the table owner and authenticates staff
    itself), and one explicit ``service_role`` policy so the "RLS enabled, no
    policy" lint stays quiet.
    """
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                EXECUTE 'REVOKE ALL ON TABLE {table} FROM anon';
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                EXECUTE 'REVOKE ALL ON TABLE {table} FROM authenticated';
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                EXECUTE 'CREATE POLICY {table}_service_role_all ON {table} '
                        'FOR ALL TO service_role USING (true) WITH CHECK (true)';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    # 1. The same first-party visitor identifier can span multiple sessions.
    op.create_table(
        "tracking_visitors",
        id_column(),
        sa.Column("first_seen_at", TS, nullable=False, server_default=sa.text("now()")),
        sa.Column("last_seen_at", TS, nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("last_seen_at >= first_seen_at", name="ck_tracking_visitors_seen_order"),
    )
    # "Anonymous visitors seen in this period" / retention pruning both range
    # scan the heartbeat column.
    op.create_index("ix_tracking_visitors_last_seen", "tracking_visitors", ["last_seen_at"])

    # 2. One row per browsing session. Store a sanitized landing URL.
    op.create_table(
        "tracking_sessions",
        id_column(),
        sa.Column("visitor_id", UUID, sa.ForeignKey("tracking_visitors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("started_at", TS, nullable=False, server_default=sa.text("now()")),
        sa.Column("last_activity_at", TS, nullable=False, server_default=sa.text("now()")),
        sa.Column("ended_at", TS, nullable=True),
        sa.Column("landing_url", sa.Text(), nullable=True),
        sa.Column("initial_referrer_url", sa.Text(), nullable=True),
        sa.Column("device_type", sa.String(24), nullable=True),
        sa.Column("browser_family", sa.String(80), nullable=True),
        sa.Column("os_family", sa.String(80), nullable=True),
        sa.CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ck_tracking_sessions_time_order"),
    )
    op.create_index("ix_tracking_sessions_visitor_started", "tracking_sessions", ["visitor_id", "started_at"])
    # Sessions per day/week: the composite above cannot serve a started_at-only
    # range because visitor_id leads it.
    op.create_index("ix_tracking_sessions_started_at", "tracking_sessions", ["started_at"])

    # 3. Each incoming marketing attribution touch, including direct/organic.
    op.create_table(
        "tracking_marketing_touches",
        id_column(),
        sa.Column("session_id", UUID, sa.ForeignKey("tracking_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("occurred_at", TS, nullable=False, server_default=sa.text("now()")),
        sa.Column("source", sa.String(80), nullable=False),
        sa.Column("channel", sa.String(80), nullable=False),
        sa.Column("utm_source", sa.String(255), nullable=True),
        sa.Column("utm_medium", sa.String(255), nullable=True),
        sa.Column("utm_campaign", sa.String(500), nullable=True),
        sa.Column("utm_id", sa.String(255), nullable=True),
        sa.Column("utm_term", sa.Text(), nullable=True),
        sa.Column("utm_content", sa.Text(), nullable=True),
        sa.Column("platform_campaign_id", sa.String(255), nullable=True),
        sa.Column("platform_adset_id", sa.String(255), nullable=True),
        sa.Column("platform_ad_id", sa.String(255), nullable=True),
        sa.Column("gclid", sa.Text(), nullable=True),
        sa.Column("gbraid", sa.Text(), nullable=True),
        sa.Column("wbraid", sa.Text(), nullable=True),
        sa.Column("gad_source", sa.String(80), nullable=True),
        sa.Column("fbclid", sa.Text(), nullable=True),
        sa.Column("fbp", sa.Text(), nullable=True),
        sa.Column("fbc", sa.Text(), nullable=True),
        sa.Column("landing_url", sa.Text(), nullable=True),
        sa.Column("referrer_url", sa.Text(), nullable=True),
    )
    op.create_index("ix_tracking_touches_session_occurred", "tracking_marketing_touches", ["session_id", "occurred_at"])
    op.create_index("ix_tracking_touches_campaign", "tracking_marketing_touches", ["utm_campaign"])
    # One partial index per ad click identifier: the offline conversion join
    # looks a click id up directly, and most rows have neither id.
    op.create_index("ix_tracking_touches_gclid", "tracking_marketing_touches", ["gclid"], postgresql_where=sa.text("gclid IS NOT NULL"))
    op.create_index("ix_tracking_touches_fbclid", "tracking_marketing_touches", ["fbclid"], postgresql_where=sa.text("fbclid IS NOT NULL"))
    # Channel/source reports inside a date range filter on occurred_at.
    op.create_index("ix_tracking_touches_occurred_at", "tracking_marketing_touches", ["occurred_at"])

    # 4. Each distinct page view, including SPA route changes.
    op.create_table(
        "tracking_page_views",
        id_column(),
        sa.Column("session_id", UUID, sa.ForeignKey("tracking_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("page_path", sa.Text(), nullable=False),
        sa.Column("page_url", sa.Text(), nullable=True),
        sa.Column("page_title", sa.String(500), nullable=True),
        sa.Column("started_at", TS, nullable=False, server_default=sa.text("now()")),
        sa.Column("ended_at", TS, nullable=True),
        sa.Column("active_duration_ms", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_scroll_pct", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.CheckConstraint("active_duration_ms >= 0", name="ck_tracking_page_views_duration"),
        sa.CheckConstraint("max_scroll_pct BETWEEN 0 AND 100", name="ck_tracking_page_views_scroll"),
        sa.CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ck_tracking_page_views_time_order"),
    )
    op.create_index("ix_tracking_page_views_session_started", "tracking_page_views", ["session_id", "started_at"])
    op.create_index("ix_tracking_page_views_path_started", "tracking_page_views", ["page_path", "started_at"])
    # Page views over time (all pages) and retention pruning: page_path leads
    # the index above, so a time-only range needs its own b-tree.
    op.create_index("ix_tracking_page_views_started_at", "tracking_page_views", ["started_at"])

    # 5. Aggregated time per page section, not individual scroll events.
    op.create_table(
        "tracking_section_engagements",
        id_column(),
        sa.Column("page_view_id", UUID, sa.ForeignKey("tracking_page_views.id", ondelete="CASCADE"), nullable=False),
        sa.Column("section_key", sa.String(120), nullable=False),
        sa.Column("visible_duration_ms", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("active_visible_duration_ms", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_visibility_pct", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("page_view_id", "section_key", name="uq_tracking_sections_page_key"),
        sa.CheckConstraint("visible_duration_ms >= 0", name="ck_tracking_sections_visible_ms"),
        sa.CheckConstraint("active_visible_duration_ms BETWEEN 0 AND visible_duration_ms", name="ck_tracking_sections_active_ms"),
        sa.CheckConstraint("max_visibility_pct BETWEEN 0 AND 100", name="ck_tracking_sections_visibility"),
    )

    # 6. Allowlisted behavioral events. Never put submitted PII in properties.
    op.create_table(
        "tracking_events",
        id_column(),
        sa.Column("session_id", UUID, sa.ForeignKey("tracking_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("page_view_id", UUID, sa.ForeignKey("tracking_page_views.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("element_key", sa.String(160), nullable=True),
        sa.Column("occurred_at", TS, nullable=False, server_default=sa.text("now()")),
        sa.Column("properties", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_tracking_events_session_occurred", "tracking_events", ["session_id", "occurred_at"])
    op.create_index("ix_tracking_events_type_occurred", "tracking_events", ["event_type", "occurred_at"])
    op.create_index("ix_tracking_events_page", "tracking_events", ["page_view_id"])
    # Cross-event volume ("all events last 7 days") ignores event_type.
    op.create_index("ix_tracking_events_occurred_at", "tracking_events", ["occurred_at"])

    # 7. Append-only history of consent choices (and later withdrawals).
    # Visitor/session may be unknown when consent is rejected.
    op.create_table(
        "tracking_consent_events",
        id_column(),
        sa.Column("visitor_id", UUID, sa.ForeignKey("tracking_visitors.id", ondelete="SET NULL"), nullable=True),
        sa.Column("session_id", UUID, sa.ForeignKey("tracking_sessions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("analytics_allowed", sa.Boolean(), nullable=False),
        sa.Column("ads_storage_allowed", sa.Boolean(), nullable=False),
        sa.Column("ad_user_data_allowed", sa.Boolean(), nullable=False),
        sa.Column("ad_personalization_allowed", sa.Boolean(), nullable=False),
        sa.Column("consent_source", sa.String(80), nullable=False),
        sa.Column("notice_version", sa.String(80), nullable=True),
        sa.Column("region_code", sa.String(20), nullable=True),
        sa.Column("recorded_at", TS, nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_tracking_consent_visitor_recorded", "tracking_consent_events", ["visitor_id", "recorded_at"])
    op.create_index("ix_tracking_consent_session", "tracking_consent_events", ["session_id"])
    # Consent audit by period ("how many rejected ads_storage last month").
    op.create_index("ix_tracking_consent_recorded", "tracking_consent_events", ["recorded_at"])

    # 8. Exactly one attribution row per existing append-only form submission.
    # Nullable references also support submissions with no permitted tracking.
    op.create_table(
        "form_submission_attributions",
        id_column(),
        sa.Column("form_submission_id", UUID, sa.ForeignKey("form_submissions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id", UUID, sa.ForeignKey("leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("visitor_id", UUID, sa.ForeignKey("tracking_visitors.id", ondelete="SET NULL"), nullable=True),
        sa.Column("session_id", UUID, sa.ForeignKey("tracking_sessions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("page_view_id", UUID, sa.ForeignKey("tracking_page_views.id", ondelete="SET NULL"), nullable=True),
        sa.Column("first_touch_id", UUID, sa.ForeignKey("tracking_marketing_touches.id", ondelete="SET NULL"), nullable=True),
        sa.Column("last_touch_id", UUID, sa.ForeignKey("tracking_marketing_touches.id", ondelete="SET NULL"), nullable=True),
        created_at_column(),
        sa.UniqueConstraint("form_submission_id", name="uq_form_submission_attributions_submission"),
    )
    op.create_index("ix_form_attributions_lead", "form_submission_attributions", ["lead_id"])
    op.create_index("ix_form_attributions_visitor", "form_submission_attributions", ["visitor_id"])
    op.create_index("ix_form_attributions_session", "form_submission_attributions", ["session_id"])
    op.create_index("ix_form_attributions_page", "form_submission_attributions", ["page_view_id"])
    op.create_index("ix_form_attributions_first_touch", "form_submission_attributions", ["first_touch_id"])
    op.create_index("ix_form_attributions_last_touch", "form_submission_attributions", ["last_touch_id"])

    # 9. Known lead <-> visitor association, verified via a submitted form etc.
    op.create_table(
        "lead_visitor_links",
        sa.Column("lead_id", UUID, sa.ForeignKey("leads.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("visitor_id", UUID, sa.ForeignKey("tracking_visitors.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("link_method", sa.String(60), nullable=False),
        sa.Column("linked_at", TS, nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_lead_visitor_links_visitor", "lead_visitor_links", ["visitor_id"])

    # 10. Only eligible conversions that were scheduled/sent to ad platforms.
    # A stable (platform, external_event_id) pair makes retries idempotent.
    op.create_table(
        "ad_conversion_sync_events",
        id_column(),
        sa.Column("lead_id", UUID, sa.ForeignKey("leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("form_submission_id", UUID, sa.ForeignKey("form_submissions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("website_event_id", UUID, sa.ForeignKey("tracking_events.id", ondelete="SET NULL"), nullable=True),
        sa.Column("consent_event_id", UUID, sa.ForeignKey("tracking_consent_events.id", ondelete="SET NULL"), nullable=True),
        sa.Column("platform", sa.String(24), nullable=False),
        sa.Column("event_name", sa.String(120), nullable=False),
        sa.Column("external_event_id", sa.String(200), nullable=False),
        sa.Column("conversion_occurred_at", TS, nullable=False),
        sa.Column("conversion_value", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency_code", sa.String(3), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_attempted_at", TS, nullable=True),
        sa.Column("next_attempt_at", TS, nullable=True),
        sa.Column("sent_at", TS, nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        created_at_column(),
        sa.UniqueConstraint("platform", "external_event_id", name="uq_ad_sync_platform_event_id"),
        sa.CheckConstraint("platform IN ('google_ads', 'meta')", name="ck_ad_sync_platform"),
        sa.CheckConstraint("status IN ('pending', 'sent', 'failed', 'suppressed')", name="ck_ad_sync_status"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_ad_sync_attempts"),
        sa.CheckConstraint("conversion_value IS NULL OR conversion_value >= 0", name="ck_ad_sync_value"),
    )
    op.create_index("ix_ad_sync_status_retry", "ad_conversion_sync_events", ["status", "next_attempt_at"])
    op.create_index("ix_ad_sync_lead", "ad_conversion_sync_events", ["lead_id"])
    op.create_index("ix_ad_sync_submission", "ad_conversion_sync_events", ["form_submission_id"])
    op.create_index("ix_ad_sync_website_event", "ad_conversion_sync_events", ["website_event_id"])
    op.create_index("ix_ad_sync_consent_event", "ad_conversion_sync_events", ["consent_event_id"])
    # Conversion reporting per platform within a date range.
    op.create_index("ix_ad_sync_platform_occurred", "ad_conversion_sync_events", ["platform", "conversion_occurred_at"])

    # --- Security -----------------------------------------------------------
    # Tracking rows are personal data: same deny-by-default posture as ``leads``
    # and ``form_submissions``. Dropping the tables in ``downgrade`` removes the
    # policies with them.
    for table in (
        "tracking_visitors",
        "tracking_sessions",
        "tracking_marketing_touches",
        "tracking_page_views",
        "tracking_section_engagements",
        "tracking_events",
        "tracking_consent_events",
        "form_submission_attributions",
        "lead_visitor_links",
        "ad_conversion_sync_events",
    ):
        _deny_by_default_rls(table)


def downgrade() -> None:
    # Reverse dependency order. Explicitly destructive: removes tracking data.
    op.drop_table("ad_conversion_sync_events")
    op.drop_table("lead_visitor_links")
    op.drop_table("form_submission_attributions")
    op.drop_table("tracking_consent_events")
    op.drop_table("tracking_events")
    op.drop_table("tracking_section_engagements")
    op.drop_table("tracking_page_views")
    op.drop_table("tracking_marketing_touches")
    op.drop_table("tracking_sessions")
    op.drop_table("tracking_visitors")

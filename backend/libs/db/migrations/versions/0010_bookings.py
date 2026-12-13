"""Online booking — resumable drafts, confirmed appointments and their answers.

Creates exactly what ``backend.libs.contracts.models.booking`` describes
(BookCallStrategy.md §5):

* ``booking_drafts`` — the wizard's saved work. Deliberately **not** a lead: an
  abandoned form must not pollute the pipeline, so only a confirmed booking
  creates one (decision D7).
* ``bookings`` — one confirmed Calendly appointment, holding the links the
  visitor needs and the location actually used, so staff can see when a
  conference kind was unavailable and the event type default was applied.
* ``booking_question_answers`` — the questionnaire snapshotted against the lead.
  ``lead_id`` is denormalised so "every answer for this lead" needs no join, and
  ``question_label`` is copied so a later wording change cannot rewrite history.

Indexes follow the pipeline convention: ascending composites for "upcoming
bookings in this state", because Postgres serves the requested DESC ordering
with a backward scan.

Row level security is deny-by-default, the same posture as ``users``,
``form_submissions`` and ``leads``: the API authenticates staff itself, so no
policy is granted to Supabase's ``anon``/``authenticated`` roles.

Revision ID: 0010_bookings
Revises: 0009_consent_personalization
Create Date: 2026-12-10
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# Plain assignments, never annotations: libs/db/migration_graph.py parses this
# file with ast and only reads ast.Assign nodes, so an annotated header would
# make the repo report the previous revision as head.
revision = "0010_bookings"
down_revision = "0009_consent_personalization"
branch_labels = None
depends_on = None


def _deny_by_default_rls(table: str) -> None:
    """Close a new public table to Supabase's ``anon``/``authenticated`` roles."""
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
    # ``booking_drafts`` is referenced by ``bookings``, so it is created first.
    op.create_table(
        "booking_drafts",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        # The token is returned to the browser once; only its SHA-256 digest is
        # stored, so a database leak cannot be replayed against the draft API.
        sa.Column("token_hash", sa.Text(), nullable=False),
        # draft | confirming | booked | abandoned | expired
        sa.Column(
            "status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'draft'"),
        ),
        # Option slugs from services/booking/src/domain/booking_form.json and
        # website/data/booking.json.
        sa.Column("profession", sa.Text(), nullable=True),
        # phone | teams | zoom
        sa.Column("meeting_method", sa.Text(), nullable=True),
        sa.Column("slot_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "invitee_timezone",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'Europe/London'"),
        ),
        sa.Column("first_name", sa.Text(), nullable=True),
        sa.Column("last_name", sa.Text(), nullable=True),
        sa.Column("email", sa.Text(), nullable=True),
        # E.164 for dialling and de-duplication; the raw input beside it.
        sa.Column("telephone", sa.Text(), nullable=True),
        sa.Column("telephone_raw", sa.Text(), nullable=True),
        # {question_id: string[]} plus the __other free-text entries.
        sa.Column(
            "answers",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        # Written by the deferred quote flow; nullable by design.
        sa.Column("quote_reference", sa.Text(), nullable=True),
        # The page the wizard was opened from (e.g. /gp-partners/).
        sa.Column("source_page", sa.Text(), nullable=True),
        # Set at confirm; SET NULL so removing a lead never destroys the draft.
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("token_hash", name="uq_booking_drafts_token_hash"),
    )

    # The expiry sweep and the read-time "is this draft still valid" check.
    op.create_index("ix_booking_drafts_expires_at", "booking_drafts", ["expires_at"])
    op.create_index("ix_booking_drafts_lead_id", "booking_drafts", ["lead_id"])

    op.create_table(
        "bookings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        # Shown to the visitor and used in staff search (SIAL-261215-K7QP2M).
        sa.Column("booking_ref", sa.Text(), nullable=False),
        # One booking per draft; SET NULL keeps the appointment if the draft is
        # ever purged, because the booking is the record of what happened.
        sa.Column(
            "draft_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("booking_drafts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Keeps the door open for another provider without a migration.
        sa.Column(
            "provider",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'calendly'"),
        ),
        sa.Column("meeting_method", sa.Text(), nullable=False),
        # Slug, for reporting by profession.
        sa.Column("profession", sa.Text(), nullable=True),
        # end_utc comes from the Calendly event, never start + 30.
        sa.Column("start_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("invitee_timezone", sa.Text(), nullable=False),
        # Stored per row so a future second event type is data, not a migration.
        sa.Column("event_type_uri", sa.Text(), nullable=False),
        # What we asked Calendly for: zoom_conference |
        # microsoft_teams_conference | inbound_call | custom, or null for the
        # event type default.
        sa.Column("location_kind", sa.Text(), nullable=True),
        sa.Column("location_value", sa.Text(), nullable=True),
        # True when the requested kind was not configured on the event type and
        # Calendly's default was used — staff must know before dialling.
        sa.Column(
            "location_fallback",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("invitee_uri", sa.Text(), nullable=True),
        sa.Column("event_uri", sa.Text(), nullable=True),
        sa.Column("cancel_url", sa.Text(), nullable=True),
        sa.Column("reschedule_url", sa.Text(), nullable=True),
        sa.Column("join_url", sa.Text(), nullable=True),
        # booked | cancelled | rescheduled | failed
        sa.Column(
            "status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'booked'"),
        ),
        # The "book without answering" escape hatch (decision D6).
        sa.Column(
            "questions_skipped",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        # {"tags": [...], "priority": "high"} — internal only, never shown.
        sa.Column(
            "qualification",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        # Calendly's POST /invitees is not idempotent, so this unique key is
        # what stands between a double click and a double booking.
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        # Invitee + event payloads, the evidence for what Calendly accepted.
        sa.Column(
            "raw_response",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("booking_ref", name="uq_bookings_booking_ref"),
        sa.UniqueConstraint("draft_id", name="uq_bookings_draft_id"),
        sa.UniqueConstraint("invitee_uri", name="uq_bookings_invitee_uri"),
        sa.UniqueConstraint("idempotency_key", name="uq_bookings_idempotency_key"),
    )

    # "What is on today", and the same range scan narrowed by state, by person
    # or by meeting method. Ascending; Postgres scans backwards for DESC reads.
    op.create_index("ix_bookings_start_utc", "bookings", ["start_utc"])
    op.create_index(
        "ix_bookings_lead_id_start", "bookings", ["lead_id", "start_utc"]
    )
    op.create_index("ix_bookings_status_start", "bookings", ["status", "start_utc"])
    op.create_index(
        "ix_bookings_meeting_method_start",
        "bookings",
        ["meeting_method", "start_utc"],
    )

    op.create_table(
        "booking_question_answers",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "booking_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bookings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Denormalised so "all answers for a lead" is one index scan.
        sa.Column(
            "lead_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Stable id from the questionnaire, e.g. current_accountant_status.
        sa.Column("question_id", sa.Text(), nullable=False),
        # universal | a … j
        sa.Column("section", sa.Text(), nullable=False),
        # Snapshot, so a later wording change does not rewrite history.
        sa.Column("question_label", sa.Text(), nullable=False),
        # single | multi | text | number
        sa.Column("answer_type", sa.Text(), nullable=False),
        sa.Column(
            "answer_values",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        # Free text, including the "Other — please specify" detail.
        sa.Column("answer_text", sa.Text(), nullable=True),
        # Render order inside the section.
        sa.Column(
            "position",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "booking_id",
            "question_id",
            name="uq_booking_answers_booking_question",
        ),
    )

    op.create_index(
        "ix_booking_answers_lead_id", "booking_question_answers", ["lead_id"]
    )

    # --- Triggers and security ---------------------------------------------
    # ``set_updated_at()`` was created by ``0001_baseline``; recreated here so
    # this revision stands on its own if the baseline is ever squashed.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
        BEGIN
            NEW.updated_at := now();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER booking_drafts_set_updated_at
        BEFORE UPDATE ON booking_drafts
        FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        """
    )
    op.execute(
        """
        CREATE TRIGGER bookings_set_updated_at
        BEFORE UPDATE ON bookings
        FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        """
    )

    # A draft holds a name, an email and a phone number; a booking is a real
    # calendar event. Both are personal data: deny by default, like ``leads``.
    _deny_by_default_rls("booking_drafts")
    _deny_by_default_rls("bookings")
    _deny_by_default_rls("booking_question_answers")


def downgrade() -> None:
    # Children first: answers reference bookings, bookings references drafts.
    # Dropping a table removes its indexes, trigger and policies with it.
    op.drop_table("booking_question_answers")
    op.execute("DROP TRIGGER IF EXISTS bookings_set_updated_at ON bookings")
    op.drop_table("bookings")
    op.execute("DROP TRIGGER IF EXISTS booking_drafts_set_updated_at ON booking_drafts")
    op.drop_table("booking_drafts")

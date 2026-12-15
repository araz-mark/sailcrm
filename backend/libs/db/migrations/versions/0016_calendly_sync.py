"""Calendly sync — booking provenance, cancellation/reschedule links and webhook inbox.

BookCallStrategy.md §6.2 post-launch sync: the website wizard only knows about
appointments it booked itself, while meetings can also be booked directly in
Calendly, and either side can cancel or reschedule afterwards. This revision
adds the storage that lets one service mirror all of it:

* ``bookings.source`` — ``website`` for rows the wizard created, ``calendly_sync``
  for meetings imported from Calendly (a later wizard confirm adopts the row).
* ``bookings.cancelled_at`` / ``cancellation_reason`` / ``cancelled_by`` — who
  ended the appointment and why, mirrored from Calendly or written by staff.
* ``bookings.last_synced_at`` — when the reconciliation sweep last confirmed
  the row still matches Calendly.
* ``bookings.previous_invitee_uri`` / ``next_invitee_uri`` and
  ``rescheduled_from_id`` / ``rescheduled_to_id`` — a reschedule is two invitees
  (canceled old, created new) delivered in either order, so the link is stored
  on both rows.
* ``calendly_webhook_events`` — the durable inbox for Calendly webhook
  deliveries: verified and stored synchronously, applied asynchronously, keyed
  by ``(event, payload.uri)`` so retries are idempotent.

``lead_sources`` gains ``calendly_meeting`` so a meeting imported from Calendly
can be told apart from one booked through the website wizard.

Revision ID: 0016_calendly_sync
Revises: 0015_leads_city_from_client_geo
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# Plain assignments, never annotations: libs/db/migration_graph.py parses this
# file with ast and only reads ast.Assign nodes.
revision = "0016_calendly_sync"
down_revision = "0015_leads_city_from_client_geo"
branch_labels = None
depends_on = None

_SOURCE_SLUG = "calendly_meeting"
_SOURCE_NAME = "Calendly - Direct"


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
    op.add_column(
        "bookings",
        sa.Column(
            "source",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'website'"),
        ),
    )
    op.add_column(
        "bookings",
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("bookings", sa.Column("cancellation_reason", sa.Text(), nullable=True))
    op.add_column("bookings", sa.Column("cancelled_by", sa.Text(), nullable=True))
    op.add_column(
        "bookings",
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("bookings", sa.Column("previous_invitee_uri", sa.Text(), nullable=True))
    op.add_column("bookings", sa.Column("next_invitee_uri", sa.Text(), nullable=True))
    op.add_column(
        "bookings",
        sa.Column(
            "rescheduled_from_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bookings.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "bookings",
        sa.Column(
            "rescheduled_to_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bookings.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_bookings_rescheduled_from_id", "bookings", ["rescheduled_from_id"]
    )
    op.create_index("ix_bookings_rescheduled_to_id", "bookings", ["rescheduled_to_id"])
    op.create_index("ix_bookings_event_uri", "bookings", ["event_uri"])

    op.create_table(
        "calendly_webhook_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        # invitee.created | invitee.canceled
        sa.Column("event_type", sa.Text(), nullable=False),
        # f"{event}:{payload.uri}" — a redelivery collides instead of replaying.
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column("invitee_uri", sa.Text(), nullable=True),
        sa.Column("event_uri", sa.Text(), nullable=True),
        # The verified delivery body exactly as Calendly sent it.
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "dedupe_key", name="uq_calendly_webhook_events_dedupe_key"
        ),
    )
    # The processor only ever looks for pending rows; the partial index keeps
    # the inbox small as processed deliveries accumulate.
    op.create_index(
        "ix_calendly_webhook_events_pending",
        "calendly_webhook_events",
        ["received_at"],
        postgresql_where=sa.text("processed_at IS NULL"),
    )
    op.create_index(
        "ix_calendly_webhook_events_received_at",
        "calendly_webhook_events",
        ["received_at"],
    )
    _deny_by_default_rls("calendly_webhook_events")

    # Appended to the end of the list: position belongs to staff, so a seeded
    # row must never shuffle the order they chose.
    op.execute(
        f"""
        INSERT INTO lead_sources (slug, name, position)
        SELECT '{_SOURCE_SLUG}', '{_SOURCE_NAME}', COALESCE(MAX(position) + 1, 0)
        FROM lead_sources
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    # A seeded row is only removed while nothing points at it: leads.source is
    # a RESTRICT foreign key, so a used row has to survive.
    op.execute(
        f"""
        DELETE FROM lead_sources
        WHERE slug = '{_SOURCE_SLUG}'
          AND NOT EXISTS (SELECT 1 FROM leads WHERE source = '{_SOURCE_SLUG}')
        """
    )
    op.drop_index(
        "ix_calendly_webhook_events_received_at",
        table_name="calendly_webhook_events",
    )
    op.drop_index(
        "ix_calendly_webhook_events_pending",
        table_name="calendly_webhook_events",
    )
    op.drop_table("calendly_webhook_events")
    op.drop_index("ix_bookings_event_uri", table_name="bookings")
    op.drop_index("ix_bookings_rescheduled_to_id", table_name="bookings")
    op.drop_index("ix_bookings_rescheduled_from_id", table_name="bookings")
    op.drop_column("bookings", "rescheduled_to_id")
    op.drop_column("bookings", "rescheduled_from_id")
    op.drop_column("bookings", "next_invitee_uri")
    op.drop_column("bookings", "previous_invitee_uri")
    op.drop_column("bookings", "last_synced_at")
    op.drop_column("bookings", "cancelled_by")
    op.drop_column("bookings", "cancellation_reason")
    op.drop_column("bookings", "cancelled_at")
    op.drop_column("bookings", "source")

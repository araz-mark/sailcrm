"""Track the page a booking came from, and file the booking lead properly.

Three small additions, all in service of BookCallStrategy.md §6.2 — "the
appointment is a lead":

* ``booking_drafts.page_url`` / ``referrer`` — the wizard now sends the page it
  was opened on and how the visitor arrived, so the submission a booking
  creates carries the same tracking evidence a web enquiry does. Both are
  nullable: a browser still running the previous script books exactly as
  before, and the submission falls back to ``source_page``.
* ``lead_stages`` gains ``meeting_booked`` — the stage a confirmed appointment
  files its lead under, instead of dropping it in ``new`` where it looks like
  an unworked enquiry.
* ``lead_sources`` gains ``website_online_meeting`` — the source a website
  booking is filed under, so the source filter can tell a booked call from a
  form fill.

Both seed rows use ``ON CONFLICT DO NOTHING``: a company that already created a
stage or source under the same name keeps theirs, and the slug this code
prefers resolves to whatever can still take a lead.

Revision ID: 0011_booking_tracking
Revises: 0010_bookings
Create Date: 2026-12-11
"""

from alembic import op
import sqlalchemy as sa

# Plain assignments, never annotations: libs/db/migration_graph.py parses this
# file with ast and only reads ast.Assign nodes.
revision = "0011_booking_tracking"
down_revision = "0010_bookings"
branch_labels = None
depends_on = None

_STAGE_SLUG = "meeting_booked"
_STAGE_NAME = "Meeting Booked"
_SOURCE_SLUG = "website_online_meeting"
_SOURCE_NAME = "Website - Online Meeting"


def upgrade() -> None:
    op.add_column("booking_drafts", sa.Column("page_url", sa.Text(), nullable=True))
    op.add_column("booking_drafts", sa.Column("referrer", sa.Text(), nullable=True))

    # Appended to the end of each list: position belongs to staff, so a seeded
    # row must never shuffle the order they chose.
    op.execute(
        f"""
        INSERT INTO lead_stages (slug, name, position)
        SELECT '{_STAGE_SLUG}', '{_STAGE_NAME}', COALESCE(MAX(position) + 1, 0)
        FROM lead_stages
        ON CONFLICT DO NOTHING
        """
    )
    op.execute(
        f"""
        INSERT INTO lead_sources (slug, name, position)
        SELECT '{_SOURCE_SLUG}', '{_SOURCE_NAME}', COALESCE(MAX(position) + 1, 0)
        FROM lead_sources
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    # A seeded row is only removed while nothing points at it: leads.stage and
    # leads.source are RESTRICT foreign keys, so a used row has to survive.
    op.execute(
        f"""
        DELETE FROM lead_stages
        WHERE slug = '{_STAGE_SLUG}'
          AND NOT EXISTS (SELECT 1 FROM leads WHERE stage = '{_STAGE_SLUG}')
        """
    )
    op.execute(
        f"""
        DELETE FROM lead_sources
        WHERE slug = '{_SOURCE_SLUG}'
          AND NOT EXISTS (SELECT 1 FROM leads WHERE source = '{_SOURCE_SLUG}')
        """
    )
    op.drop_column("booking_drafts", "referrer")
    op.drop_column("booking_drafts", "page_url")

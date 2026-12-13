"""Staff notification bell: a durable feed behind the live WebSocket push.

The marketing site writes enquiries straight into ``leads``, and staff only find
out about them by reloading. A WebSocket push fixes the latency, but a push is
not a record: a browser that was closed, a laptop that was asleep or a dropped
connection would lose the thread entirely. So the feed is a table and the push
is only the notification *channel* for it.

One row per recipient (not per event), because read state is per person: three
staff fanned out from one lead arrive as three rows and one of them may be read
while the others are not.

``kind`` is text rather than an enum — adding a notification type is a product
change, not a schema migration. ``entity_type``/``entity_id`` deliberately carry
no foreign key: a notification is a log entry and must survive the lead being
deleted.

Indexes follow the pipeline convention: an ascending
``(recipient_id, created_at, id)`` composite serves the newest-first page with a
backward scan, and a partial index on the unread rows keeps the badge count off
the table heap.

Row level security is deny-by-default, the same posture as ``users``, ``leads``
and ``bookings``: the API authenticates staff itself and connects as the table
owner, so no policy is granted to Supabase's ``anon``/``authenticated`` roles.

Revision ID: 0013_staff_notifications
Revises: 0012_recaptcha_evidence
Create Date: 2026-12-13
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# Plain assignments, never annotations: libs/db/migration_graph.py parses this
# file with ast and only reads ast.Assign nodes, so an annotated header would
# make the repo report the previous revision as head.
revision = "0013_staff_notifications"
down_revision = "0012_recaptcha_evidence"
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
    op.create_table(
        "notifications",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        # The person whose bell holds this entry. CASCADE: a deleted account
        # does not need a bell describing work it can no longer do.
        sa.Column(
            "recipient_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # "lead.created" | "lead.assigned" | "booking.created" (open string).
        # The comment must match `contracts/models/notification.py`, otherwise
        # `alembic check` reports a diff that never was a real change.
        sa.Column(
            "kind",
            sa.Text(),
            nullable=False,
            comment="lead.created | lead.assigned | booking.created (open string).",
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        # CRM route the bell opens (e.g. /leads, /bookings).
        sa.Column("link", sa.Text(), nullable=True),
        # What the entry is about; no foreign key on purpose (log survives a
        # deleted lead).
        sa.Column("entity_type", sa.Text(), nullable=True),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        # Copy of the facts a pop-up renders, so the wording survives without
        # re-reading the lead.
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        # NULL = unread. A timestamp rather than a boolean so "when did they
        # see it" stays answerable.
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "btrim(title) <> ''", name="ck_notifications_title_not_blank"
        ),
    )

    # Newest-first paging per recipient.
    op.create_index(
        "ix_notifications_recipient_created_at",
        "notifications",
        ["recipient_id", "created_at", "id"],
    )
    # Unread badge: answered from the index alone.
    op.create_index(
        "ix_notifications_recipient_unread",
        "notifications",
        ["recipient_id"],
        postgresql_where=sa.text("read_at IS NULL"),
    )

    _deny_by_default_rls("notifications")


def downgrade() -> None:
    op.drop_index("ix_notifications_recipient_unread", table_name="notifications")
    op.drop_index("ix_notifications_recipient_created_at", table_name="notifications")
    op.drop_table("notifications")

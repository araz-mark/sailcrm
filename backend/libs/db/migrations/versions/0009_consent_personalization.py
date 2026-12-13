"""Consent records gain an independent personalisation flag.

Personalisation is a separate purpose from analytics and advertising, so the
choice has to be stored separately: deriving it from either of the others would
either lose the decision or invent one. Existing rows are backfilled ``false`` —
a visitor who accepted analytics or marketing before this column existed never
granted personalisation, and the banner must not pretend they did.

Revision ID: 0009_consent_personalization
Revises: 0008_newsletter_subscribers
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

revision = "0009_consent_personalization"
down_revision = "0008_newsletter_subscribers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tracking_consent_events",
        sa.Column(
            "personalization_allowed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    # The default exists only to backfill the existing rows; inserts name the
    # column explicitly, exactly like the other consent booleans.
    op.alter_column(
        "tracking_consent_events", "personalization_allowed", server_default=None
    )


def downgrade() -> None:
    op.drop_column("tracking_consent_events", "personalization_allowed")

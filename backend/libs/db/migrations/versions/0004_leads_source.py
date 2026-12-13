"""Add the acquisition channel to ``leads``.

Every enquiry already in the table arrived through a website form, so the
column is added ``NOT NULL`` with ``'website'`` as the server default: that
value backfills the existing rows and stamps every row the public intake
creates without changing its INSERT.

``source`` is a short string rather than an enum because the channel set is
expected to grow (``referral``, ``phone``, ``manual``, …) and a new value must
not require a migration.

Revision ID: 0004_leads_source
Revises: 0003_lead_pipeline_fields
Create Date: 2026-11-19
"""

from alembic import op
import sqlalchemy as sa

revision = "0004_leads_source"
down_revision = "0003_lead_pipeline_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "leads",
        sa.Column(
            "source",
            sa.String(length=40),
            nullable=False,
            server_default=sa.text("'website'"),
        ),
    )
    # Same shape as the other list filters: newest first, ascending index so
    # Postgres serves the DESC ordering with a backwards scan.
    op.create_index(
        "ix_leads_source_created_at",
        "leads",
        ["source", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_leads_source_created_at", table_name="leads")
    op.drop_column("leads", "source")

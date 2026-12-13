"""Lead pipeline fields — stage rename, ownership, business details, milestones.

Extends the ``leads`` table created by ``0002_form_submissions`` with the data
staff capture while working an enquiry:

* ``leads.status`` -> ``leads.stage`` (and the enum type ``leadstatus`` ->
  ``leadstage``, plus the new ``cold_lead`` stage)
* ``assigned_to`` -> ``owner`` (values are carried across, not dropped)
* ``followers`` (uuid[]) and ``tags`` (text[]) — GIN-indexed for containment
* practice address/business columns and the contact's ``role``
* ``priority`` and ``open_status`` enums, plus ``followup_date``
* ``closed_at`` / ``won_at`` / ``cold_lead_at`` milestone timestamps, written
  by the service when the corresponding state is entered

Only additive and renaming changes: existing rows keep their stage, and RLS is
already enabled on the table by the previous revision.

Revision ID: 0003_lead_pipeline_fields
Revises: 0002_form_submissions
Create Date: 2026-11-18
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_lead_pipeline_fields"
down_revision = "0002_form_submissions"
branch_labels = None
depends_on = None

# ``create_type=False``: the types are created explicitly below, so adding a
# column must not emit a second CREATE TYPE.
_LEAD_PRIORITY = postgresql.ENUM(
    "high", "medium", "low", name="lead_priority", create_type=False
)
_LEAD_OPEN_STATUS = postgresql.ENUM(
    "active", "inactive", name="lead_open_status", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()

    # --- status -> stage ----------------------------------------------------
    # Type first: the column default is an expression over the type, so the
    # rename propagates to it automatically.
    op.execute("ALTER TYPE leadstatus RENAME TO leadstage")
    op.execute("ALTER TYPE leadstage ADD VALUE IF NOT EXISTS 'cold_lead'")
    op.execute("ALTER TABLE leads RENAME COLUMN status TO stage")
    op.execute("ALTER INDEX ix_leads_status_created_at RENAME TO ix_leads_stage_created_at")

    _LEAD_PRIORITY.create(bind, checkfirst=True)
    _LEAD_OPEN_STATUS.create(bind, checkfirst=True)

    # --- assigned_to -> owner ----------------------------------------------
    # Add the new column, carry the values over, then drop the old one so a
    # partially-assigned pipeline is not lost on a table that already has rows.
    op.add_column("leads", sa.Column("owner", postgresql.UUID(as_uuid=True), nullable=True))
    op.execute("UPDATE leads SET owner = assigned_to WHERE assigned_to IS NOT NULL")
    op.create_foreign_key(
        "fk_leads_owner_users",
        "leads",
        "users",
        ["owner"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_leads_owner_created_at", "leads", ["owner", "created_at", "id"])
    op.drop_index("ix_leads_assigned_to_created_at", table_name="leads")
    op.drop_column("leads", "assigned_to")

    # --- business details ---------------------------------------------------
    op.add_column(
        "leads",
        sa.Column(
            "followers",
            postgresql.ARRAY(postgresql.UUID(as_uuid=True)),
            nullable=False,
            server_default=sa.text("'{}'::uuid[]"),
        ),
    )
    op.add_column("leads", sa.Column("business_name", sa.String(length=200), nullable=True))
    op.add_column("leads", sa.Column("street_address", sa.String(length=255), nullable=True))
    op.add_column("leads", sa.Column("city", sa.String(length=120), nullable=True))
    op.add_column("leads", sa.Column("postal_code", sa.String(length=20), nullable=True))
    op.add_column("leads", sa.Column("website", sa.String(length=255), nullable=True))
    op.add_column("leads", sa.Column("role", sa.String(length=120), nullable=True))

    # --- pipeline state -----------------------------------------------------
    op.add_column(
        "leads",
        sa.Column(
            "priority",
            _LEAD_PRIORITY,
            nullable=False,
            server_default=sa.text("'medium'::lead_priority"),
        ),
    )
    op.add_column("leads", sa.Column("followup_date", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "leads",
        sa.Column(
            "tags",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
    )
    op.add_column(
        "leads",
        sa.Column(
            "open_status",
            _LEAD_OPEN_STATUS,
            nullable=False,
            server_default=sa.text("'active'::lead_open_status"),
        ),
    )
    op.add_column("leads", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("leads", sa.Column("won_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("leads", sa.Column("cold_lead_at", sa.DateTime(timezone=True), nullable=True))

    # --- indexes for the new filters ---------------------------------------
    op.create_index(
        "ix_leads_priority_created_at", "leads", ["priority", "created_at", "id"]
    )
    # Range scan for "due a follow-up", not a sort.
    op.create_index("ix_leads_followup_date", "leads", ["followup_date"])
    # Array containment cannot use a b-tree.
    op.create_index("ix_leads_tags", "leads", ["tags"], postgresql_using="gin")
    op.create_index("ix_leads_followers", "leads", ["followers"], postgresql_using="gin")


def downgrade() -> None:
    # Note: the ``cold_lead`` value added to ``leadstage`` cannot be removed —
    # PostgreSQL has no DROP VALUE. It is inert once no column uses the type.
    op.drop_index("ix_leads_followers", table_name="leads")
    op.drop_index("ix_leads_tags", table_name="leads")
    op.drop_index("ix_leads_followup_date", table_name="leads")
    op.drop_index("ix_leads_priority_created_at", table_name="leads")

    for column in (
        "cold_lead_at",
        "won_at",
        "closed_at",
        "open_status",
        "tags",
        "followup_date",
        "priority",
        "role",
        "website",
        "postal_code",
        "city",
        "street_address",
        "business_name",
        "followers",
    ):
        op.drop_column("leads", column)

    _LEAD_OPEN_STATUS.drop(op.get_bind(), checkfirst=True)
    _LEAD_PRIORITY.drop(op.get_bind(), checkfirst=True)

    # --- owner -> assigned_to ----------------------------------------------
    op.add_column(
        "leads", sa.Column("assigned_to", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.execute("UPDATE leads SET assigned_to = owner WHERE owner IS NOT NULL")
    op.create_foreign_key(
        "leads_assigned_to_fkey",
        "leads",
        "users",
        ["assigned_to"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_leads_assigned_to_created_at", "leads", ["assigned_to", "created_at", "id"]
    )
    op.drop_index("ix_leads_owner_created_at", table_name="leads")
    op.drop_constraint("fk_leads_owner_users", "leads", type_="foreignkey")
    op.drop_column("leads", "owner")

    # --- stage -> status ----------------------------------------------------
    op.execute("ALTER INDEX ix_leads_stage_created_at RENAME TO ix_leads_status_created_at")
    op.execute("ALTER TABLE leads RENAME COLUMN stage TO status")
    op.execute("ALTER TYPE leadstage RENAME TO leadstatus")

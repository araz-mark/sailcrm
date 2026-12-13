"""Add lead service tables for Hajj & Umrah CRM

Revision ID: a3b4c5d6e7f8
Revises: f8a9b0c1d2e3
Create Date: 2026-08-01

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "a3b4c5d6e7f8"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None

LEAD_TABLES = (
    "lead_tag_map",
    "lead_documents",
    "lead_pipeline_status_history",
    "lead_tasks",
    "lead_notes",
    "lead_activities",
    "lead_travel_requests",
    "lead_tags",
    "leads",
)

LEAD_ENUMS = (
    "lead_document_type",
    "lead_tag_name",
    "lead_task_status",
    "lead_activity_event_type",
    "lead_package_category",
    "lead_travel_type",
    "lead_active_status",
    "lead_source",
    "lead_pipeline_status",
)


def _create_enum(name: str, values: list[str]) -> postgresql.ENUM:
    enum_type = postgresql.ENUM(*values, name=name, create_type=False)
    enum_type.create(op.get_bind(), checkfirst=True)
    return enum_type


def upgrade() -> None:
    lead_pipeline_status = _create_enum(
        "lead_pipeline_status",
        [
            "new",
            "quotation_draft",
            "quotation_shared",
            "invoice_generated",
            "won",
            "not_interested",
            "not_responding",
            "lost",
        ],
    )
    lead_source = _create_enum(
        "lead_source",
        ["whatsapp", "facebook", "website", "g_ads", "referral", "other"],
    )
    lead_active_status = _create_enum("lead_active_status", ["active", "inactive"])
    lead_travel_type = _create_enum("lead_travel_type", ["umrah", "hajj"])
    lead_package_category = _create_enum(
        "lead_package_category",
        ["star_5", "star_4", "star_3", "star_2", "economy", "sharing"],
    )
    lead_activity_event_type = _create_enum(
        "lead_activity_event_type",
        [
            "lead_created",
            "package_generated",
            "package_updated",
            "note_added",
            "task_created",
            "pipeline_status_changed",
            "user_assigned",
        ],
    )
    lead_task_status = _create_enum(
        "lead_task_status",
        ["pending", "in_progress", "completed", "cancelled"],
    )
    lead_tag_name = _create_enum(
        "lead_tag_name",
        [
            "group_booking",
            "ramadan",
            "repeat_customer",
            "vip",
            "high_priority",
            "window_shopping",
            "serious_buyers",
        ],
    )
    lead_document_type = _create_enum(
        "lead_document_type",
        [
            "quotation",
            "invoice",
            "payment_proof",
            "passport",
            "visas",
            "itinerary",
            "booking_vouchers",
            "other",
        ],
    )

    op.create_table(
        "leads",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_number", sa.String(length=32), nullable=False),
        sa.Column("customer_name", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=50), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column(
            "pipeline_status",
            lead_pipeline_status,
            nullable=False,
            server_default=sa.text("'new'::lead_pipeline_status"),
        ),
        sa.Column("assigned_user", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "source",
            lead_source,
            nullable=False,
            server_default=sa.text("'other'::lead_source"),
        ),
        sa.Column(
            "active_status",
            lead_active_status,
            nullable=False,
            server_default=sa.text("'active'::lead_active_status"),
        ),
        sa.Column("won_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lost_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_user"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "lead_number",
            name="uq_leads_tenant_lead_number",
        ),
    )
    op.create_index("ix_leads_tenant_id", "leads", ["tenant_id"])
    op.create_index("ix_leads_pipeline_status", "leads", ["pipeline_status"])
    op.create_index("ix_leads_assigned_user", "leads", ["assigned_user"])
    op.create_index("ix_leads_tenant_phone", "leads", ["tenant_id", "phone"])
    op.create_index("ix_leads_tenant_email", "leads", ["tenant_id", "email"])
    op.create_index("ix_leads_tenant_created_at", "leads", ["tenant_id", "created_at"])
    op.create_index(
        "ix_leads_tenant_pipeline_status",
        "leads",
        ["tenant_id", "pipeline_status"],
    )
    op.create_index(
        "ix_leads_tenant_assigned_user",
        "leads",
        ["tenant_id", "assigned_user"],
    )

    op.create_table(
        "lead_travel_requests",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("travel_type", lead_travel_type, nullable=False),
        sa.Column("departure_city", sa.String(length=128), nullable=True),
        sa.Column("expected_departure_date", sa.Date(), nullable=True),
        sa.Column("expected_return_date", sa.Date(), nullable=True),
        sa.Column("total_days", sa.Integer(), nullable=True),
        sa.Column("days_in_makkah", sa.Integer(), nullable=True),
        sa.Column("days_in_medinah", sa.Integer(), nullable=True),
        sa.Column("adults", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("children", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("infants", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("preferred_package_category", lead_package_category, nullable=True),
        sa.Column("budget", sa.Numeric(12, 2), nullable=True),
        sa.Column("flexible_dates", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("special_requirements", sa.Text(), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_lead_travel_requests_tenant_id", "lead_travel_requests", ["tenant_id"])
    op.create_index("ix_lead_travel_requests_lead_id", "lead_travel_requests", ["lead_id"])
    op.create_index(
        "ix_lead_travel_requests_tenant_lead",
        "lead_travel_requests",
        ["tenant_id", "lead_id"],
    )

    op.create_table(
        "lead_activities",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", lead_activity_event_type, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_lead_activities_tenant_id", "lead_activities", ["tenant_id"])
    op.create_index("ix_lead_activities_lead_id", "lead_activities", ["lead_id"])
    op.create_index("ix_lead_activities_event_type", "lead_activities", ["event_type"])
    op.create_index("ix_lead_activities_created_at", "lead_activities", ["created_at"])
    op.create_index(
        "ix_lead_activities_tenant_lead",
        "lead_activities",
        ["tenant_id", "lead_id"],
    )
    op.create_index(
        "ix_lead_activities_tenant_created_at",
        "lead_activities",
        ["tenant_id", "created_at"],
    )

    op.create_table(
        "lead_notes",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_lead_notes_tenant_id", "lead_notes", ["tenant_id"])
    op.create_index("ix_lead_notes_lead_id", "lead_notes", ["lead_id"])
    op.create_index("ix_lead_notes_tenant_lead", "lead_notes", ["tenant_id", "lead_id"])
    op.create_index(
        "ix_lead_notes_tenant_created_at",
        "lead_notes",
        ["tenant_id", "created_at"],
    )

    op.create_table(
        "lead_tasks",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("task_due_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "task_status",
            lead_task_status,
            nullable=False,
            server_default=sa.text("'pending'::lead_task_status"),
        ),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_lead_tasks_tenant_id", "lead_tasks", ["tenant_id"])
    op.create_index("ix_lead_tasks_lead_id", "lead_tasks", ["lead_id"])
    op.create_index("ix_lead_tasks_task_due_date", "lead_tasks", ["task_due_date"])
    op.create_index("ix_lead_tasks_task_status", "lead_tasks", ["task_status"])
    op.create_index("ix_lead_tasks_tenant_lead", "lead_tasks", ["tenant_id", "lead_id"])
    op.create_index(
        "ix_lead_tasks_tenant_due_date",
        "lead_tasks",
        ["tenant_id", "task_due_date"],
    )
    op.create_index("ix_lead_tasks_tenant_status", "lead_tasks", ["tenant_id", "task_status"])

    op.create_table(
        "lead_tags",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("tag", lead_tag_name, nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("tenant_id", "tag", name="uq_lead_tags_tenant_tag"),
    )
    op.create_index("ix_lead_tags_tenant_id", "lead_tags", ["tenant_id"])
    op.create_index("ix_lead_tags_tenant_tag", "lead_tags", ["tenant_id", "tag"])

    op.create_table(
        "lead_pipeline_status_history",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("pipeline_status", lead_pipeline_status, nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index(
        "ix_lead_pipeline_status_history_tenant_id",
        "lead_pipeline_status_history",
        ["tenant_id"],
    )
    op.create_index(
        "ix_lead_pipeline_status_history_lead_id",
        "lead_pipeline_status_history",
        ["lead_id"],
    )
    op.create_index(
        "ix_lead_pipeline_status_history_pipeline_status",
        "lead_pipeline_status_history",
        ["pipeline_status"],
    )
    op.create_index(
        "ix_lead_pipeline_history_tenant_lead",
        "lead_pipeline_status_history",
        ["tenant_id", "lead_id"],
    )
    op.create_index(
        "ix_lead_pipeline_history_tenant_updated_at",
        "lead_pipeline_status_history",
        ["tenant_id", "updated_at"],
    )

    op.create_table(
        "lead_documents",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("document_type", lead_document_type, nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("document_url", sa.String(length=2048), nullable=False),
        sa.Column("uploaded_by", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_lead_documents_tenant_id", "lead_documents", ["tenant_id"])
    op.create_index("ix_lead_documents_lead_id", "lead_documents", ["lead_id"])
    op.create_index("ix_lead_documents_document_type", "lead_documents", ["document_type"])
    op.create_index(
        "ix_lead_documents_tenant_lead",
        "lead_documents",
        ["tenant_id", "lead_id"],
    )
    op.create_index(
        "ix_lead_documents_tenant_type",
        "lead_documents",
        ["tenant_id", "document_type"],
    )

    op.create_table(
        "lead_tag_map",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("tag_id", UUID(as_uuid=True), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tag_id"], ["lead_tags.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("lead_id", "tag_id", name="uq_lead_tag_map_lead_tag"),
    )
    op.create_index("ix_lead_tag_map_tenant_id", "lead_tag_map", ["tenant_id"])
    op.create_index("ix_lead_tag_map_lead_id", "lead_tag_map", ["lead_id"])
    op.create_index("ix_lead_tag_map_tag_id", "lead_tag_map", ["tag_id"])
    op.create_index(
        "ix_lead_tag_map_tenant_lead",
        "lead_tag_map",
        ["tenant_id", "lead_id"],
    )

    for table in LEAD_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY {table}_tenant_isolation_policy ON {table}
            FOR ALL
            USING (
                tenant_id = current_setting('app.current_tenant_id', true)
            )
            WITH CHECK (
                tenant_id = current_setting('app.current_tenant_id', true)
            );
            """
        )
        op.execute(f"GRANT ALL ON {table} TO postgres;")


def downgrade() -> None:
    for table in LEAD_TABLES:
        op.execute(
            f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};"
        )
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_lead_tag_map_tenant_lead", table_name="lead_tag_map")
    op.drop_index("ix_lead_tag_map_tag_id", table_name="lead_tag_map")
    op.drop_index("ix_lead_tag_map_lead_id", table_name="lead_tag_map")
    op.drop_index("ix_lead_tag_map_tenant_id", table_name="lead_tag_map")
    op.drop_table("lead_tag_map")

    op.drop_index("ix_lead_documents_tenant_type", table_name="lead_documents")
    op.drop_index("ix_lead_documents_tenant_lead", table_name="lead_documents")
    op.drop_index("ix_lead_documents_document_type", table_name="lead_documents")
    op.drop_index("ix_lead_documents_lead_id", table_name="lead_documents")
    op.drop_index("ix_lead_documents_tenant_id", table_name="lead_documents")
    op.drop_table("lead_documents")

    op.drop_index(
        "ix_lead_pipeline_history_tenant_updated_at",
        table_name="lead_pipeline_status_history",
    )
    op.drop_index(
        "ix_lead_pipeline_history_tenant_lead",
        table_name="lead_pipeline_status_history",
    )
    op.drop_index(
        "ix_lead_pipeline_status_history_pipeline_status",
        table_name="lead_pipeline_status_history",
    )
    op.drop_index(
        "ix_lead_pipeline_status_history_lead_id",
        table_name="lead_pipeline_status_history",
    )
    op.drop_index(
        "ix_lead_pipeline_status_history_tenant_id",
        table_name="lead_pipeline_status_history",
    )
    op.drop_table("lead_pipeline_status_history")

    op.drop_index("ix_lead_tags_tenant_tag", table_name="lead_tags")
    op.drop_index("ix_lead_tags_tenant_id", table_name="lead_tags")
    op.drop_table("lead_tags")

    op.drop_index("ix_lead_tasks_tenant_status", table_name="lead_tasks")
    op.drop_index("ix_lead_tasks_tenant_due_date", table_name="lead_tasks")
    op.drop_index("ix_lead_tasks_tenant_lead", table_name="lead_tasks")
    op.drop_index("ix_lead_tasks_task_status", table_name="lead_tasks")
    op.drop_index("ix_lead_tasks_task_due_date", table_name="lead_tasks")
    op.drop_index("ix_lead_tasks_lead_id", table_name="lead_tasks")
    op.drop_index("ix_lead_tasks_tenant_id", table_name="lead_tasks")
    op.drop_table("lead_tasks")

    op.drop_index("ix_lead_notes_tenant_created_at", table_name="lead_notes")
    op.drop_index("ix_lead_notes_tenant_lead", table_name="lead_notes")
    op.drop_index("ix_lead_notes_lead_id", table_name="lead_notes")
    op.drop_index("ix_lead_notes_tenant_id", table_name="lead_notes")
    op.drop_table("lead_notes")

    op.drop_index("ix_lead_activities_tenant_created_at", table_name="lead_activities")
    op.drop_index("ix_lead_activities_tenant_lead", table_name="lead_activities")
    op.drop_index("ix_lead_activities_created_at", table_name="lead_activities")
    op.drop_index("ix_lead_activities_event_type", table_name="lead_activities")
    op.drop_index("ix_lead_activities_lead_id", table_name="lead_activities")
    op.drop_index("ix_lead_activities_tenant_id", table_name="lead_activities")
    op.drop_table("lead_activities")

    op.drop_index("ix_lead_travel_requests_tenant_lead", table_name="lead_travel_requests")
    op.drop_index("ix_lead_travel_requests_lead_id", table_name="lead_travel_requests")
    op.drop_index("ix_lead_travel_requests_tenant_id", table_name="lead_travel_requests")
    op.drop_table("lead_travel_requests")

    op.drop_index("ix_leads_tenant_assigned_user", table_name="leads")
    op.drop_index("ix_leads_tenant_pipeline_status", table_name="leads")
    op.drop_index("ix_leads_tenant_created_at", table_name="leads")
    op.drop_index("ix_leads_tenant_email", table_name="leads")
    op.drop_index("ix_leads_tenant_phone", table_name="leads")
    op.drop_index("ix_leads_assigned_user", table_name="leads")
    op.drop_index("ix_leads_pipeline_status", table_name="leads")
    op.drop_index("ix_leads_tenant_id", table_name="leads")
    op.drop_table("leads")

    for enum_name in LEAD_ENUMS:
        op.execute(sa.text(f"DROP TYPE IF EXISTS {enum_name}"))

"""Add chatbot engine tables and WhatsApp report indexes.

Revision ID: b7c8d9e0f1a2
Revises: a1b2c3d4e5f6

Chat transcript stays on whatsapp_messages. These tables store qualification,
workflow position, field corrections, tool results, and summaries.

Create Date: 2026-10-06
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "b7c8d9e0f1a2"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None

CHATBOT_TABLES = (
    "chatbot_conversations",
    "chatbot_qualification",
    "chatbot_field_audit",
    "chatbot_workflow_executions",
    "chatbot_tool_executions",
    "chatbot_summaries",
)


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};")
    op.execute(
        f"""
        CREATE POLICY {table}_tenant_isolation_policy ON {table}
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def _disable_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};")
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM whatsapp_messages
                WHERE external_id IS NOT NULL
                GROUP BY tenant_id, external_id
                HAVING COUNT(*) > 1
            ) THEN
                RAISE EXCEPTION
                    'duplicate whatsapp_messages (tenant_id, external_id); resolve before uq_whatsapp_messages_tenant_external';
            END IF;
        END $$;
        """
    )
    op.create_index(
        "ix_whatsapp_chats_tenant_bot_last_message",
        "whatsapp_chats",
        ["tenant_id", "is_chatbot_active", "last_message_at"],
        unique=False,
        postgresql_ops={"last_message_at": "DESC"},
    )
    op.create_index(
        "ix_whatsapp_messages_tenant_sender_created",
        "whatsapp_messages",
        ["tenant_id", "sender_type", "created_at"],
        unique=False,
        postgresql_ops={"created_at": "DESC"},
    )
    op.create_index(
        "ix_whatsapp_messages_tenant_direction_created",
        "whatsapp_messages",
        ["tenant_id", "direction", "created_at"],
        unique=False,
        postgresql_ops={"created_at": "DESC"},
    )
    op.create_index(
        "uq_whatsapp_messages_tenant_external",
        "whatsapp_messages",
        ["tenant_id", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )

    op.create_table(
        "chatbot_conversations",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("whatsapp_chat_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "channel",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'whatsapp'"),
        ),
        sa.Column("phone_number", sa.String(length=32), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
        sa.Column(
            "actor_type",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'client'"),
        ),
        sa.Column("actor_id", sa.String(length=64), nullable=True),
        sa.Column(
            "pricing_context",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'client'"),
        ),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=True),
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
            ["tenant_id"], ["tenants.tenant_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["whatsapp_chat_id"], ["whatsapp_chats.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "status IN ('active', 'paused', 'human_handoff', 'completed', 'closed')",
            name="ck_chatbot_conversations_status",
        ),
        sa.CheckConstraint(
            "actor_type IN ('client', 'agent', 'unknown')",
            name="ck_chatbot_conversations_actor_type",
        ),
        sa.CheckConstraint(
            "pricing_context IN ('client', 'agent')",
            name="ck_chatbot_conversations_pricing_context",
        ),
        sa.CheckConstraint(
            "language IS NULL OR language IN ('roman_urdu', 'urdu', 'english')",
            name="ck_chatbot_conversations_language",
        ),
    )
    op.create_index(
        "uq_chatbot_conversations_whatsapp_chat",
        "chatbot_conversations",
        ["whatsapp_chat_id"],
        unique=True,
    )
    op.create_index(
        "ix_chatbot_conversations_tenant_phone_status",
        "chatbot_conversations",
        ["tenant_id", "phone_number", "status"],
    )
    op.create_index(
        "ix_chatbot_conversations_tenant_status_updated",
        "chatbot_conversations",
        ["tenant_id", "status", "updated_at"],
        postgresql_ops={"updated_at": "DESC"},
    )
    op.create_index(
        "ix_chatbot_conversations_tenant_lead",
        "chatbot_conversations",
        ["tenant_id", "lead_id"],
    )

    op.create_table(
        "chatbot_qualification",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("lead_type", sa.String(length=32), nullable=True),
        sa.Column("sub_type", sa.String(length=32), nullable=True),
        sa.Column(
            "fields", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "missing_fields",
            JSONB,
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'qualifying'"),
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
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.tenant_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["chatbot_conversations.id"], ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "status IN ('qualifying', 'complete')",
            name="ck_chatbot_qualification_status",
        ),
    )
    op.create_index(
        "uq_chatbot_qualification_conversation",
        "chatbot_qualification",
        ["conversation_id"],
        unique=True,
    )
    op.create_index(
        "ix_chatbot_qualification_tenant_status_updated",
        "chatbot_qualification",
        ["tenant_id", "status", "updated_at"],
        postgresql_ops={"updated_at": "DESC"},
    )
    op.create_index(
        "ix_chatbot_qualification_tenant_lead_type",
        "chatbot_qualification",
        ["tenant_id", "lead_type", "sub_type"],
    )

    op.create_table(
        "chatbot_field_audit",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("whatsapp_message_id", UUID(as_uuid=True), nullable=True),
        sa.Column("field_name", sa.String(length=64), nullable=False),
        sa.Column("old_value", JSONB, nullable=True),
        sa.Column("new_value", JSONB, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.tenant_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["chatbot_conversations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["whatsapp_message_id"], ["whatsapp_messages.id"], ondelete="SET NULL"
        ),
    )
    op.create_index(
        "ix_chatbot_field_audit_tenant_conversation_created",
        "chatbot_field_audit",
        ["tenant_id", "conversation_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )

    op.create_table(
        "chatbot_workflow_executions",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("workflow_id", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'running'"),
        ),
        sa.Column("last_action", sa.String(length=32), nullable=True),
        sa.Column("pause_reason", sa.String(length=64), nullable=True),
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
            ["tenant_id"], ["tenants.tenant_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["chatbot_conversations.id"], ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "status IN ('running', 'paused', 'completed')",
            name="ck_chatbot_workflow_executions_status",
        ),
        sa.CheckConstraint(
            "last_action IS NULL OR last_action IN ('ask_field', 'call_tool', 'clarify', 'handoff', 'complete')",
            name="ck_chatbot_workflow_executions_last_action",
        ),
    )
    op.create_index(
        "uq_chatbot_workflow_conversation",
        "chatbot_workflow_executions",
        ["conversation_id"],
        unique=True,
    )
    op.create_index(
        "ix_chatbot_workflow_tenant_status_updated",
        "chatbot_workflow_executions",
        ["tenant_id", "workflow_id", "status"],
    )

    op.create_table(
        "chatbot_tool_executions",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("whatsapp_message_id", UUID(as_uuid=True), nullable=True),
        sa.Column("tool_name", sa.String(length=64), nullable=False),
        sa.Column("input", JSONB, nullable=False),
        sa.Column("result", JSONB, nullable=True),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.tenant_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["chatbot_conversations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["whatsapp_message_id"], ["whatsapp_messages.id"], ondelete="SET NULL"
        ),
    )
    op.create_index(
        "ix_chatbot_tool_executions_tenant_conversation_created",
        "chatbot_tool_executions",
        ["tenant_id", "conversation_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )
    op.create_index(
        "ix_chatbot_tool_executions_tenant_tool_created",
        "chatbot_tool_executions",
        ["tenant_id", "tool_name", "success", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )

    op.create_table(
        "chatbot_summaries",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("summary", JSONB, nullable=False),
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
            ["tenant_id"], ["tenants.tenant_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["chatbot_conversations.id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        "uq_chatbot_summaries_conversation",
        "chatbot_summaries",
        ["conversation_id"],
        unique=True,
    )
    op.create_index(
        "ix_chatbot_summaries_tenant_updated",
        "chatbot_summaries",
        ["tenant_id", "updated_at"],
        postgresql_ops={"updated_at": "DESC"},
    )

    for table in CHATBOT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    for table in reversed(CHATBOT_TABLES):
        _disable_rls(table)

    op.drop_index("ix_chatbot_summaries_tenant_updated", table_name="chatbot_summaries")
    op.drop_index("uq_chatbot_summaries_conversation", table_name="chatbot_summaries")
    op.drop_table("chatbot_summaries")

    op.drop_index(
        "ix_chatbot_tool_executions_tenant_tool_created",
        table_name="chatbot_tool_executions",
    )
    op.drop_index(
        "ix_chatbot_tool_executions_tenant_conversation_created",
        table_name="chatbot_tool_executions",
    )
    op.drop_table("chatbot_tool_executions")

    op.drop_index(
        "uq_chatbot_workflow_conversation", table_name="chatbot_workflow_executions"
    )
    op.drop_index(
        "ix_chatbot_workflow_tenant_status_updated",
        table_name="chatbot_workflow_executions",
    )
    op.drop_table("chatbot_workflow_executions")

    op.drop_index(
        "ix_chatbot_field_audit_tenant_conversation_created",
        table_name="chatbot_field_audit",
    )
    op.drop_table("chatbot_field_audit")

    op.drop_index(
        "ix_chatbot_qualification_tenant_lead_type",
        table_name="chatbot_qualification",
    )
    op.drop_index(
        "ix_chatbot_qualification_tenant_status_updated",
        table_name="chatbot_qualification",
    )
    op.drop_index(
        "uq_chatbot_qualification_conversation", table_name="chatbot_qualification"
    )
    op.drop_table("chatbot_qualification")

    op.drop_index(
        "ix_chatbot_conversations_tenant_lead", table_name="chatbot_conversations"
    )
    op.drop_index(
        "ix_chatbot_conversations_tenant_status_updated",
        table_name="chatbot_conversations",
    )
    op.drop_index(
        "ix_chatbot_conversations_tenant_phone_status",
        table_name="chatbot_conversations",
    )
    op.drop_index(
        "uq_chatbot_conversations_whatsapp_chat", table_name="chatbot_conversations"
    )
    op.drop_table("chatbot_conversations")

    op.drop_index(
        "uq_whatsapp_messages_tenant_external", table_name="whatsapp_messages"
    )
    op.drop_index(
        "ix_whatsapp_messages_tenant_direction_created", table_name="whatsapp_messages"
    )
    op.drop_index(
        "ix_whatsapp_messages_tenant_sender_created", table_name="whatsapp_messages"
    )
    op.drop_index(
        "ix_whatsapp_chats_tenant_bot_last_message", table_name="whatsapp_chats"
    )

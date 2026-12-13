"""Add internal channel threads and messages

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
Create Date: 2026-08-08

Discord-style internal department communication for a Lead.

- One channel thread per (tenant_id, lead_id).
- workspace_id / package_option_id are contextual fields on the thread
  (and optional per-message package_option_id) — not part of uniqueness —
  so sales can discuss any package option under the same lead thread.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "d8e9f0a1b2c3"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None

CHANNELS_TABLE = "channels"
CHANNEL_MESSAGES_TABLE = "channel_messages"


def upgrade() -> None:
    # --- Channel thread (one per tenant lead) ---
    op.create_table(
        CHANNELS_TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", UUID(as_uuid=True), nullable=True),
        sa.Column("package_option_id", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "name",
            sa.String(length=100),
            nullable=False,
            server_default=sa.text("'#InternalChannels'"),
        ),
        sa.Column(
            "last_message_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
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
            ["lead_id"],
            ["leads.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["package_workspaces.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["package_option_id"],
            ["package_options.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "lead_id",
            name="uq_internal_channels_tenant_lead",
        ),
    )

    op.create_index(
        "ix_internal_channels_tenant_id",
        CHANNELS_TABLE,
        ["tenant_id"],
    )
    op.create_index(
        "ix_internal_channels_lead_id",
        CHANNELS_TABLE,
        ["lead_id"],
    )
    op.create_index(
        "ix_internal_channels_workspace_id",
        CHANNELS_TABLE,
        ["workspace_id"],
    )
    op.create_index(
        "ix_internal_channels_package_option_id",
        CHANNELS_TABLE,
        ["package_option_id"],
    )
    op.create_index(
        "ix_internal_channels_tenant_lead",
        CHANNELS_TABLE,
        ["tenant_id", "lead_id"],
    )
    op.create_index(
        "ix_internal_channels_tenant_workspace",
        CHANNELS_TABLE,
        ["tenant_id", "workspace_id"],
    )
    op.create_index(
        "ix_internal_channels_tenant_last_message_at",
        CHANNELS_TABLE,
        ["tenant_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
    )

    op.execute(f"ALTER TABLE {CHANNELS_TABLE} ENABLE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {CHANNELS_TABLE}_tenant_isolation_policy
        ON {CHANNELS_TABLE}
        FOR ALL
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
        )
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
        );
        """
    )
    op.execute(f"GRANT ALL ON {CHANNELS_TABLE} TO postgres;")

    # --- Messages (thread history) ---
    op.create_table(
        CHANNEL_MESSAGES_TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("channel_id", UUID(as_uuid=True), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", UUID(as_uuid=True), nullable=True),
        sa.Column("author_user_id", UUID(as_uuid=True), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "package_option_id",
            UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column(
            "mentioned_roles",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column(
            "mentioned_user_ids",
            postgresql.ARRAY(UUID(as_uuid=True)),
            nullable=False,
            server_default=sa.text("'{}'::uuid[]"),
        ),
        sa.Column(
            "created_at",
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
            ["channel_id"],
            [f"{CHANNELS_TABLE}.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["lead_id"],
            ["leads.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["package_workspaces.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["author_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["package_option_id"],
            ["package_options.id"],
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "char_length(btrim(body)) > 0",
            name="ck_channel_messages_body_not_blank",
        ),
    )

    op.create_index(
        "ix_channel_messages_tenant_id",
        CHANNEL_MESSAGES_TABLE,
        ["tenant_id"],
    )
    op.create_index(
        "ix_channel_messages_channel_id",
        CHANNEL_MESSAGES_TABLE,
        ["channel_id"],
    )
    op.create_index(
        "ix_channel_messages_lead_id",
        CHANNEL_MESSAGES_TABLE,
        ["lead_id"],
    )
    op.create_index(
        "ix_channel_messages_workspace_id",
        CHANNEL_MESSAGES_TABLE,
        ["workspace_id"],
    )
    op.create_index(
        "ix_channel_messages_author_user_id",
        CHANNEL_MESSAGES_TABLE,
        ["author_user_id"],
    )
    op.create_index(
        "ix_channel_messages_package_option_id",
        CHANNEL_MESSAGES_TABLE,
        ["package_option_id"],
    )
    op.create_index(
        "ix_channel_messages_tenant_channel",
        CHANNEL_MESSAGES_TABLE,
        ["tenant_id", "channel_id"],
    )
    op.create_index(
        "ix_channel_messages_channel_created_at",
        CHANNEL_MESSAGES_TABLE,
        ["channel_id", "created_at"],
    )
    op.create_index(
        "ix_channel_messages_tenant_created_at",
        CHANNEL_MESSAGES_TABLE,
        ["tenant_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )
    # Keyset pagination: (created_at, id) within a channel
    op.create_index(
        "ix_channel_messages_channel_created_at_id",
        CHANNEL_MESSAGES_TABLE,
        ["channel_id", "created_at", "id"],
    )
    # Fast body fetch by lead / workspace (INCLUDE enables index-only scans)
    op.create_index(
        "ix_channel_messages_tenant_lead_created_at",
        CHANNEL_MESSAGES_TABLE,
        ["tenant_id", "lead_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
        postgresql_include=["body"],
    )
    op.create_index(
        "ix_channel_messages_tenant_workspace_created_at",
        CHANNEL_MESSAGES_TABLE,
        ["tenant_id", "workspace_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
        postgresql_include=["body"],
    )

    op.execute(f"ALTER TABLE {CHANNEL_MESSAGES_TABLE} ENABLE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {CHANNEL_MESSAGES_TABLE}_tenant_isolation_policy
        ON {CHANNEL_MESSAGES_TABLE}
        FOR ALL
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
        )
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
        );
        """
    )
    op.execute(f"GRANT ALL ON {CHANNEL_MESSAGES_TABLE} TO postgres;")


def downgrade() -> None:
    op.execute(
        f"DROP POLICY IF EXISTS {CHANNEL_MESSAGES_TABLE}_tenant_isolation_policy "
        f"ON {CHANNEL_MESSAGES_TABLE};"
    )
    op.execute(f"ALTER TABLE {CHANNEL_MESSAGES_TABLE} DISABLE ROW LEVEL SECURITY;")

    op.drop_index(
        "ix_channel_messages_tenant_workspace_created_at",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_tenant_lead_created_at",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_channel_created_at_id",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_tenant_created_at",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_channel_created_at",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_tenant_channel",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_package_option_id",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_author_user_id",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_workspace_id",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_lead_id",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_channel_id",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_index(
        "ix_channel_messages_tenant_id",
        table_name=CHANNEL_MESSAGES_TABLE,
    )
    op.drop_table(CHANNEL_MESSAGES_TABLE)

    op.execute(
        f"DROP POLICY IF EXISTS {CHANNELS_TABLE}_tenant_isolation_policy "
        f"ON {CHANNELS_TABLE};"
    )
    op.execute(f"ALTER TABLE {CHANNELS_TABLE} DISABLE ROW LEVEL SECURITY;")

    op.drop_index(
        "ix_internal_channels_tenant_last_message_at",
        table_name=CHANNELS_TABLE,
    )
    op.drop_index(
        "ix_internal_channels_tenant_workspace",
        table_name=CHANNELS_TABLE,
    )
    op.drop_index(
        "ix_internal_channels_tenant_lead",
        table_name=CHANNELS_TABLE,
    )
    op.drop_index(
        "ix_internal_channels_package_option_id",
        table_name=CHANNELS_TABLE,
    )
    op.drop_index(
        "ix_internal_channels_workspace_id",
        table_name=CHANNELS_TABLE,
    )
    op.drop_index("ix_internal_channels_lead_id", table_name=CHANNELS_TABLE)
    op.drop_index("ix_internal_channels_tenant_id", table_name=CHANNELS_TABLE)
    op.drop_table(CHANNELS_TABLE)

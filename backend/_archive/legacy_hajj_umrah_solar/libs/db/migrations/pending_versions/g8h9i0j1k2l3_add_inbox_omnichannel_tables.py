"""Add omnichannel inbox tables (channel_accounts, conversations, messages).

Revision ID: g8h9i0j1k2l3
Revises: f7a8b9c0d1e2
Create Date: 2026-08-28

Team Inbox foundation for Messenger + Instagram (Gupshup), with optional
WhatsApp dual-write into the same conversation/message tables.

WhatsApp tenant credentials stay in ``whatsapp_configs`` (unchanged).
``channel_accounts`` stores Messenger / Instagram Page tokens and Gupshup refs.

Session / free-form window (WhatsApp, Messenger, Instagram):
- ``last_customer_message_at`` — last inbound customer message
- ``session_window_expires_at`` — that timestamp + 24 hours
- Trigger keeps ``session_window_expires_at`` in sync when the customer
  timestamp changes
- Helper ``inbox_session_window_open(expires_at)`` for send-time checks

Hot list query (open chats, recent activity)::

    WHERE tenant_id = ?
      AND status = 'open'
      AND last_message_at >= now() - interval '10 days'
    ORDER BY last_message_at DESC

Partial indexes on ``status = 'open'`` support that path; the 10-day bound
is applied in SQL (``now()`` is not immutable, so it cannot live in the
index predicate).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "g8h9i0j1k2l3"
down_revision = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None

CHANNEL_ACCOUNTS = "channel_accounts"
INBOX_CONVERSATIONS = "inbox_conversations"
INBOX_MESSAGES = "inbox_messages"


def upgrade() -> None:
    # --- channel_accounts (Messenger + Instagram only; WhatsApp stays separate) ---
    op.create_table(
        CHANNEL_ACCOUNTS,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column(
            "provider",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'gupshup'"),
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'disconnected'"),
        ),
        # Gupshup / Meta identity
        sa.Column("gupshup_app_id", sa.String(length=100), nullable=True),
        sa.Column("gupshup_api_key_enc", sa.Text(), nullable=True),
        sa.Column("page_id", sa.String(length=64), nullable=False),
        sa.Column("page_access_token_enc", sa.Text(), nullable=False),
        sa.Column("ig_business_id", sa.String(length=64), nullable=True),
        sa.Column("ig_username", sa.String(length=128), nullable=True),
        sa.Column("page_name", sa.String(length=255), nullable=True),
        # Webhook / verify
        sa.Column("webhook_verify_token", sa.String(length=255), nullable=True),
        sa.Column("webhook_secret_enc", sa.Text(), nullable=True),
        sa.Column("webhook_url", sa.String(length=512), nullable=True),
        # Messenger bot chrome (Gupshup publish requirements)
        sa.Column("greeting_message", sa.String(length=160), nullable=True),
        sa.Column("persistent_menu", JSONB, nullable=True),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "settings",
            JSONB,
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "channel IN ('messenger', 'instagram')",
            name="ck_channel_accounts_channel",
        ),
        sa.CheckConstraint(
            "status IN ('connected', 'disconnected', 'error', 'pending')",
            name="ck_channel_accounts_status",
        ),
        sa.CheckConstraint(
            "channel <> 'instagram' OR ig_business_id IS NOT NULL",
            name="ck_channel_accounts_ig_business_id",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "channel",
            name="uq_channel_accounts_tenant_channel",
        ),
        sa.UniqueConstraint(
            "channel",
            "page_id",
            name="uq_channel_accounts_channel_page",
        ),
    )

    op.create_index(
        "ix_channel_accounts_tenant_id",
        CHANNEL_ACCOUNTS,
        ["tenant_id"],
    )
    op.create_index(
        "ix_channel_accounts_page_id",
        CHANNEL_ACCOUNTS,
        ["page_id"],
    )
    op.create_index(
        "ix_channel_accounts_ig_business_id",
        CHANNEL_ACCOUNTS,
        ["ig_business_id"],
        postgresql_where=sa.text("ig_business_id IS NOT NULL"),
    )
    op.create_index(
        "ix_channel_accounts_tenant_status",
        CHANNEL_ACCOUNTS,
        ["tenant_id", "status"],
    )

    # --- inbox_conversations ---
    op.create_table(
        INBOX_CONVERSATIONS,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("channel_account_id", UUID(as_uuid=True), nullable=True),
        # Stable thread key: WA E.164 phone | Messenger PSID | Instagram IGSID
        sa.Column("external_thread_key", sa.String(length=128), nullable=False),
        sa.Column("customer_display_name", sa.String(length=255), nullable=True),
        sa.Column("customer_handle", sa.String(length=255), nullable=True),
        sa.Column("customer_avatar_url", sa.String(length=1024), nullable=True),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=True),
        sa.Column("assigned_user_id", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'open'"),
        ),
        sa.Column(
            "is_starred",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_bot_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "unread_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_message_preview", sa.String(length=512), nullable=True),
        # 24h free-form / customer-care window (all channels)
        sa.Column(
            "last_customer_message_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "session_window_expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "metadata_json",
            JSONB,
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["channel_account_id"],
            [f"{CHANNEL_ACCOUNTS}.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["lead_id"],
            ["leads.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_user_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "channel IN ('whatsapp', 'messenger', 'instagram')",
            name="ck_inbox_conversations_channel",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'pending', 'resolved', 'snoozed')",
            name="ck_inbox_conversations_status",
        ),
        sa.CheckConstraint(
            "unread_count >= 0",
            name="ck_inbox_conversations_unread_nonneg",
        ),
        sa.CheckConstraint(
            # Messenger/IG threads should point at a channel_account when possible;
            # WhatsApp dual-write may leave this NULL (uses whatsapp_configs).
            "channel = 'whatsapp' OR channel_account_id IS NOT NULL",
            name="ck_inbox_conversations_account_for_meta",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "channel",
            "external_thread_key",
            name="uq_inbox_conversations_tenant_channel_thread",
        ),
    )

    op.create_index(
        "ix_inbox_conversations_tenant_id",
        INBOX_CONVERSATIONS,
        ["tenant_id"],
    )
    op.create_index(
        "ix_inbox_conversations_lead_id",
        INBOX_CONVERSATIONS,
        ["lead_id"],
    )
    op.create_index(
        "ix_inbox_conversations_assigned_user_id",
        INBOX_CONVERSATIONS,
        ["assigned_user_id"],
    )
    op.create_index(
        "ix_inbox_conversations_channel_account_id",
        INBOX_CONVERSATIONS,
        ["channel_account_id"],
    )
    op.create_index(
        "ix_inbox_conversations_tenant_lead",
        INBOX_CONVERSATIONS,
        ["tenant_id", "lead_id"],
    )
    op.create_index(
        "ix_inbox_conversations_tenant_assigned",
        INBOX_CONVERSATIONS,
        ["tenant_id", "assigned_user_id"],
    )
    op.create_index(
        "ix_inbox_conversations_tenant_channel",
        INBOX_CONVERSATIONS,
        ["tenant_id", "channel"],
    )
    # Recent / All tabs (any status)
    op.create_index(
        "ix_inbox_conversations_tenant_last_message_at",
        INBOX_CONVERSATIONS,
        ["tenant_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
    )
    # Open chats ordered by activity — primary Team Inbox path;
    # filter last 10 days in the query (now() cannot be in a partial index).
    op.create_index(
        "ix_inbox_conversations_tenant_open_last_message",
        INBOX_CONVERSATIONS,
        ["tenant_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
        postgresql_where=sa.text("status = 'open'"),
    )
    # My open chats (assignee + recent activity)
    op.create_index(
        "ix_inbox_conversations_tenant_assignee_open_last_message",
        INBOX_CONVERSATIONS,
        ["tenant_id", "assigned_user_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
        postgresql_where=sa.text("status = 'open'"),
    )
    # Open chats for a lead (lead detail / deep link)
    op.create_index(
        "ix_inbox_conversations_tenant_lead_open_last_message",
        INBOX_CONVERSATIONS,
        ["tenant_id", "lead_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
        postgresql_where=sa.text("status = 'open' AND lead_id IS NOT NULL"),
    )
    # Unread badge / Unread tab
    op.create_index(
        "ix_inbox_conversations_tenant_unread",
        INBOX_CONVERSATIONS,
        ["tenant_id", "assigned_user_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
        postgresql_where=sa.text("unread_count > 0"),
    )
    # Starred tab
    op.create_index(
        "ix_inbox_conversations_tenant_starred_last_message",
        INBOX_CONVERSATIONS,
        ["tenant_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
        postgresql_where=sa.text("is_starred = true"),
    )
    # Session-window expiry scans (optional ops / SLA)
    op.create_index(
        "ix_inbox_conversations_tenant_window_expires",
        INBOX_CONVERSATIONS,
        ["tenant_id", "session_window_expires_at"],
        postgresql_where=sa.text("status = 'open'"),
    )

    # Keep session_window_expires_at = last_customer_message_at + 24 hours
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.inbox_sync_session_window()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $func$
        BEGIN
            IF NEW.last_customer_message_at IS NULL THEN
                NEW.session_window_expires_at := NULL;
            ELSIF (
                TG_OP = 'INSERT'
                OR OLD.last_customer_message_at IS DISTINCT FROM NEW.last_customer_message_at
            ) THEN
                NEW.session_window_expires_at :=
                    NEW.last_customer_message_at + INTERVAL '24 hours';
            END IF;
            NEW.updated_at := now();
            RETURN NEW;
        END;
        $func$;
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER trg_inbox_conversations_session_window
        BEFORE INSERT OR UPDATE OF last_customer_message_at
        ON {INBOX_CONVERSATIONS}
        FOR EACH ROW
        EXECUTE PROCEDURE public.inbox_sync_session_window();
        """
    )

    # Send-time helper: free-form allowed while window open
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.inbox_session_window_open(
            p_expires_at TIMESTAMPTZ
        )
        RETURNS BOOLEAN
        LANGUAGE SQL
        STABLE
        AS $func$
            SELECT p_expires_at IS NOT NULL AND p_expires_at > now();
        $func$;
        """
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.inbox_session_window_open(TIMESTAMPTZ) TO PUBLIC;"
    )

    # Webhook tenant resolution by Facebook Page ID (bypasses RLS like WA phone fn)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.inbox_tenant_by_page(
            p_channel TEXT,
            p_page_id TEXT
        )
        RETURNS TABLE (
            tenant_id VARCHAR,
            channel_account_id UUID,
            status VARCHAR
        )
        LANGUAGE SQL
        STABLE
        SECURITY DEFINER
        SET search_path = public
        AS $func$
            SELECT ca.tenant_id, ca.id, ca.status
            FROM channel_accounts ca
            WHERE ca.channel = p_channel
              AND ca.page_id = p_page_id
            LIMIT 1;
        $func$;
        """
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.inbox_tenant_by_page(TEXT, TEXT) TO PUBLIC;"
    )

    # Instagram: resolve by IG business id
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.inbox_tenant_by_ig_business(
            p_ig_business_id TEXT
        )
        RETURNS TABLE (
            tenant_id VARCHAR,
            channel_account_id UUID,
            status VARCHAR
        )
        LANGUAGE SQL
        STABLE
        SECURITY DEFINER
        SET search_path = public
        AS $func$
            SELECT ca.tenant_id, ca.id, ca.status
            FROM channel_accounts ca
            WHERE ca.channel = 'instagram'
              AND ca.ig_business_id = p_ig_business_id
            LIMIT 1;
        $func$;
        """
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.inbox_tenant_by_ig_business(TEXT) TO PUBLIC;"
    )

    # --- inbox_messages ---
    op.create_table(
        INBOX_MESSAGES,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=True),
        sa.Column("direction", sa.String(length=20), nullable=False),
        sa.Column(
            "message_type",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'text'"),
        ),
        sa.Column("sender_type", sa.String(length=20), nullable=False),
        sa.Column("sender_user_id", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "content",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'received'"),
        ),
        sa.Column(
            "metadata_json",
            JSONB,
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
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            [f"{INBOX_CONVERSATIONS}.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["lead_id"],
            ["leads.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["sender_user_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "channel IN ('whatsapp', 'messenger', 'instagram')",
            name="ck_inbox_messages_channel",
        ),
        sa.CheckConstraint(
            "direction IN ('inbound', 'outbound')",
            name="ck_inbox_messages_direction",
        ),
        sa.CheckConstraint(
            "sender_type IN ('customer', 'agent', 'bot', 'system')",
            name="ck_inbox_messages_sender_type",
        ),
        sa.CheckConstraint(
            "message_type IN ("
            "'text', 'image', 'document', 'audio', 'video', "
            "'template', 'interactive', 'story_reply', 'story_mention'"
            ")",
            name="ck_inbox_messages_message_type",
        ),
        sa.CheckConstraint(
            "status IN ('received', 'sent', 'delivered', 'read', 'failed')",
            name="ck_inbox_messages_status",
        ),
    )

    # Idempotent provider message ids (null allowed for local drafts)
    op.create_index(
        "uq_inbox_messages_tenant_channel_external",
        INBOX_MESSAGES,
        ["tenant_id", "channel", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )
    op.create_index(
        "ix_inbox_messages_tenant_id",
        INBOX_MESSAGES,
        ["tenant_id"],
    )
    op.create_index(
        "ix_inbox_messages_conversation_id",
        INBOX_MESSAGES,
        ["conversation_id"],
    )
    op.create_index(
        "ix_inbox_messages_lead_id",
        INBOX_MESSAGES,
        ["lead_id"],
    )
    op.create_index(
        "ix_inbox_messages_sender_user_id",
        INBOX_MESSAGES,
        ["sender_user_id"],
    )
    # Thread history / keyset pagination
    op.create_index(
        "ix_inbox_messages_conversation_created_at",
        INBOX_MESSAGES,
        ["conversation_id", "created_at", "id"],
        postgresql_ops={"created_at": "DESC"},
    )
    # Lead-scoped history (e.g. last 10–30 days in app filter)
    op.create_index(
        "ix_inbox_messages_tenant_lead_created",
        INBOX_MESSAGES,
        ["tenant_id", "lead_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
        postgresql_where=sa.text("lead_id IS NOT NULL"),
    )
    op.create_index(
        "ix_inbox_messages_tenant_channel_created",
        INBOX_MESSAGES,
        ["tenant_id", "channel", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )
    # Recent messages for open-inbox hydration
    op.create_index(
        "ix_inbox_messages_tenant_created",
        INBOX_MESSAGES,
        ["tenant_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )

    # --- RLS ---
    for table in (CHANNEL_ACCOUNTS, INBOX_CONVERSATIONS, INBOX_MESSAGES):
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


def downgrade() -> None:
    for table in (INBOX_MESSAGES, INBOX_CONVERSATIONS, CHANNEL_ACCOUNTS):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_inbox_messages_tenant_created", table_name=INBOX_MESSAGES)
    op.drop_index("ix_inbox_messages_tenant_channel_created", table_name=INBOX_MESSAGES)
    op.drop_index("ix_inbox_messages_tenant_lead_created", table_name=INBOX_MESSAGES)
    op.drop_index("ix_inbox_messages_conversation_created_at", table_name=INBOX_MESSAGES)
    op.drop_index("ix_inbox_messages_sender_user_id", table_name=INBOX_MESSAGES)
    op.drop_index("ix_inbox_messages_lead_id", table_name=INBOX_MESSAGES)
    op.drop_index("ix_inbox_messages_conversation_id", table_name=INBOX_MESSAGES)
    op.drop_index("ix_inbox_messages_tenant_id", table_name=INBOX_MESSAGES)
    op.drop_index("uq_inbox_messages_tenant_channel_external", table_name=INBOX_MESSAGES)
    op.drop_table(INBOX_MESSAGES)

    op.execute(
        "DROP FUNCTION IF EXISTS public.inbox_tenant_by_ig_business(TEXT);"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS public.inbox_tenant_by_page(TEXT, TEXT);"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS public.inbox_session_window_open(TIMESTAMPTZ);"
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_inbox_conversations_session_window "
        f"ON {INBOX_CONVERSATIONS};"
    )
    op.execute("DROP FUNCTION IF EXISTS public.inbox_sync_session_window();")

    op.drop_index(
        "ix_inbox_conversations_tenant_window_expires",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_tenant_starred_last_message",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_tenant_unread",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_tenant_lead_open_last_message",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_tenant_assignee_open_last_message",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_tenant_open_last_message",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_tenant_last_message_at",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_tenant_channel",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_tenant_assigned",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_tenant_lead",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_channel_account_id",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index(
        "ix_inbox_conversations_assigned_user_id",
        table_name=INBOX_CONVERSATIONS,
    )
    op.drop_index("ix_inbox_conversations_lead_id", table_name=INBOX_CONVERSATIONS)
    op.drop_index("ix_inbox_conversations_tenant_id", table_name=INBOX_CONVERSATIONS)
    op.drop_table(INBOX_CONVERSATIONS)

    op.drop_index("ix_channel_accounts_tenant_status", table_name=CHANNEL_ACCOUNTS)
    op.drop_index("ix_channel_accounts_ig_business_id", table_name=CHANNEL_ACCOUNTS)
    op.drop_index("ix_channel_accounts_page_id", table_name=CHANNEL_ACCOUNTS)
    op.drop_index("ix_channel_accounts_tenant_id", table_name=CHANNEL_ACCOUNTS)
    op.drop_table(CHANNEL_ACCOUNTS)

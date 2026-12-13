"""Add the WhatsApp chat/message store and the omnichannel inbox tables.

Revision ID: c2d3e4f5a6b7
Revises: f1a2b3c4d5e6
Create Date: 2026-11-13

The WhatsApp service and the Team Inbox service were both written before this
database had anywhere to put a conversation, so this revision lands the two
halves they need to work end to end:

* ``whatsapp_chats`` / ``whatsapp_messages`` - the source of truth for one
  WhatsApp thread and its text messages (media types are already in the
  ``messagetype`` enum and are carried by ``metadata_json``);
* ``channel_accounts`` - Messenger / Instagram page credentials, created now
  because ``inbox_conversations.channel_account_id`` references it;
* ``inbox_conversations`` / ``inbox_messages`` - the shared queue the CRM
  reads and replies from. Every WhatsApp row is mirrored here (see
  ``ConversationService.dual_write_whatsapp_message``).

Differences from the parked ``pending_versions`` revisions:

* ``lead_id`` references ``contacts.id``, not ``leads.id`` - the CRM lead table
  in this database is ``contacts``, so the parked FKs could never be created.
* ``whatsapp_tenant_by_phone`` compares digits-only on both sides, so a
  destination arriving as ``+92 300 1234567`` still resolves the tenant whose
  stored config is ``923001234567``.

RLS note: every table is tenant-isolated but only ``whatsapp_chats`` and the
three inbox tables are FORCED. ``whatsapp_messages`` is deliberately left
unforced because Gupshup delivery receipts are matched by ``external_id``
before any tenant is known (the row's ``tenant_id`` is read back from the
update). The application role is ``postgres``, which bypasses RLS anyway, so
isolation in practice comes from the explicit ``WHERE tenant_id = ...``
filters in the services.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "c2d3e4f5a6b7"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None

WHATSAPP_CHATS = "whatsapp_chats"
WHATSAPP_MESSAGES = "whatsapp_messages"
CHANNEL_ACCOUNTS = "channel_accounts"
INBOX_CONVERSATIONS = "inbox_conversations"
INBOX_MESSAGES = "inbox_messages"

# The CRM lead table; ``lead_id`` columns point here, not at a ``leads`` table.
_LEADS_TABLE = "contacts"

_TENANT_POLICY_SUFFIX = "_tenant_isolation_policy"


def _create_enums() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'messagedirection') THEN
                CREATE TYPE messagedirection AS ENUM ('INBOUND', 'OUTBOUND');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'messagetype') THEN
                CREATE TYPE messagetype AS ENUM (
                    'TEXT',
                    'IMAGE',
                    'DOCUMENT',
                    'AUDIO',
                    'VIDEO',
                    'TEMPLATE',
                    'INTERACTIVE'
                );
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'sendertype') THEN
                CREATE TYPE sendertype AS ENUM ('CUSTOMER', 'AGENT', 'BOT', 'SYSTEM');
            END IF;
        END$$;
        """
    )


def _apply_tenant_policy(table: str, *, force: bool) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    if force:
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"DROP POLICY IF EXISTS {table}{_TENANT_POLICY_SUFFIX} ON {table};")
    op.execute(
        f"""
        CREATE POLICY {table}{_TENANT_POLICY_SUFFIX} ON {table}
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute(f"GRANT ALL ON {table} TO postgres;")


def _whatsapp_chats() -> None:
    op.create_table(
        WHATSAPP_CHATS,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "session_id",
            sa.String(length=128),
            nullable=False,
            comment="Chatbot session key, 'wa:{phone}'.",
        ),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "customer_phone",
            sa.String(length=20),
            nullable=False,
            comment="Digits only, e.g. 923001234567.",
        ),
        sa.Column("customer_name", sa.String(length=255), nullable=True),
        sa.Column(
            "is_chatbot_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
            comment="Per-chat AI handover switch; the tenant master switch lives in whatsapp_configs.",
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True),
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
            [f"{_LEADS_TABLE}.id"],
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "customer_phone",
            name="uq_whatsapp_chats_tenant_customer_phone",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "session_id",
            name="uq_whatsapp_chats_tenant_session",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'closed')",
            name="ck_whatsapp_chats_status",
        ),
    )
    op.create_index("ix_whatsapp_chats_tenant_id", WHATSAPP_CHATS, ["tenant_id"])
    op.create_index("ix_whatsapp_chats_lead_id", WHATSAPP_CHATS, ["lead_id"])
    op.create_index(
        "ix_whatsapp_chats_tenant_lead_id", WHATSAPP_CHATS, ["tenant_id", "lead_id"]
    )
    op.create_index(
        "ix_whatsapp_chats_tenant_last_message_at",
        WHATSAPP_CHATS,
        ["tenant_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
    )


def _whatsapp_messages() -> None:
    # Raw SQL: the enumerated columns are PostgreSQL enums shared with the
    # whatsapp service's SQLAlchemy contract models.
    op.execute(
        f"""
        CREATE TABLE {WHATSAPP_MESSAGES} (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            tenant_id VARCHAR(50) NOT NULL,
            chat_id UUID NOT NULL,
            lead_id UUID,
            direction messagedirection NOT NULL,
            message_type messagetype NOT NULL DEFAULT 'TEXT',
            sender_type sendertype NOT NULL,
            content TEXT NOT NULL,
            external_id VARCHAR(255),
            status VARCHAR(20) NOT NULL DEFAULT 'sent',
            metadata_json JSONB,
            sender_id UUID,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (id),
            FOREIGN KEY (chat_id) REFERENCES {WHATSAPP_CHATS} (id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id) REFERENCES tenants (tenant_id) ON DELETE CASCADE,
            FOREIGN KEY (lead_id) REFERENCES {_LEADS_TABLE} (id) ON DELETE SET NULL
        )
        """
    )
    op.create_index("ix_whatsapp_messages_tenant_id", WHATSAPP_MESSAGES, ["tenant_id"])
    op.create_index("ix_whatsapp_messages_lead_id", WHATSAPP_MESSAGES, ["lead_id"])
    op.create_index(
        "ix_whatsapp_messages_external_id", WHATSAPP_MESSAGES, ["external_id"]
    )
    op.create_index(
        "ix_whatsapp_messages_tenant_chat_created",
        WHATSAPP_MESSAGES,
        ["tenant_id", "chat_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )
    # Lead gear: recent messages for one lead (CRM Whatsapp tab).
    op.create_index(
        "ix_whatsapp_messages_tenant_lead_created",
        WHATSAPP_MESSAGES,
        ["tenant_id", "lead_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )


def _channel_accounts() -> None:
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
        sa.Column("gupshup_app_id", sa.String(length=100), nullable=True),
        sa.Column("gupshup_api_key_enc", sa.Text(), nullable=True),
        sa.Column("page_id", sa.String(length=64), nullable=False),
        sa.Column("page_access_token_enc", sa.Text(), nullable=False),
        sa.Column("ig_business_id", sa.String(length=64), nullable=True),
        sa.Column("ig_username", sa.String(length=128), nullable=True),
        sa.Column("page_name", sa.String(length=255), nullable=True),
        sa.Column("webhook_verify_token", sa.String(length=255), nullable=True),
        sa.Column("webhook_secret_enc", sa.Text(), nullable=True),
        sa.Column("webhook_url", sa.String(length=512), nullable=True),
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
    op.create_index("ix_channel_accounts_tenant_id", CHANNEL_ACCOUNTS, ["tenant_id"])
    op.create_index("ix_channel_accounts_page_id", CHANNEL_ACCOUNTS, ["page_id"])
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


def _inbox_conversations() -> None:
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
        sa.Column(
            "external_thread_key",
            sa.String(length=128),
            nullable=False,
            comment="Stable thread key: WhatsApp phone, Messenger PSID, Instagram IGSID.",
        ),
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
            [f"{_LEADS_TABLE}.id"],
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
            # WhatsApp threads resolve their credentials through
            # whatsapp_configs, so they carry no channel_account.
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
        "ix_inbox_conversations_tenant_id", INBOX_CONVERSATIONS, ["tenant_id"]
    )
    op.create_index(
        "ix_inbox_conversations_lead_id", INBOX_CONVERSATIONS, ["lead_id"]
    )
    op.create_index(
        "ix_inbox_conversations_assigned_user_id",
        INBOX_CONVERSATIONS,
        ["assigned_user_id"],
    )
    op.create_index(
        "ix_inbox_conversations_tenant_channel", INBOX_CONVERSATIONS, ["tenant_id", "channel"]
    )
    # The list query: tenant + activity window, newest first.
    op.create_index(
        "ix_inbox_conversations_tenant_last_message_at",
        INBOX_CONVERSATIONS,
        ["tenant_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
    )
    op.create_index(
        "ix_inbox_conversations_tenant_unread",
        INBOX_CONVERSATIONS,
        ["tenant_id", "assigned_user_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
        postgresql_where=sa.text("unread_count > 0"),
    )
    op.create_index(
        "ix_inbox_conversations_tenant_starred",
        INBOX_CONVERSATIONS,
        ["tenant_id", "last_message_at"],
        postgresql_ops={"last_message_at": "DESC"},
        postgresql_where=sa.text("is_starred = true"),
    )


def _inbox_messages() -> None:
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
            [f"{_LEADS_TABLE}.id"],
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
    # A provider message id is unique per tenant, so a retried webhook cannot
    # duplicate the thread row (local drafts carry no external id).
    op.create_index(
        "uq_inbox_messages_tenant_channel_external",
        INBOX_MESSAGES,
        ["tenant_id", "channel", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )
    op.create_index("ix_inbox_messages_tenant_id", INBOX_MESSAGES, ["tenant_id"])
    op.create_index(
        "ix_inbox_messages_conversation_id", INBOX_MESSAGES, ["conversation_id"]
    )
    op.create_index("ix_inbox_messages_lead_id", INBOX_MESSAGES, ["lead_id"])
    op.create_index(
        "ix_inbox_messages_conversation_created_at",
        INBOX_MESSAGES,
        ["conversation_id", "created_at", "id"],
        postgresql_ops={"created_at": "DESC"},
    )


def _session_window_helpers() -> None:
    # last_customer_message_at + 24h is the WhatsApp customer-care window; the
    # inbox refuses free-form text once it has closed.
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


def _tenant_resolver() -> None:
    # Gupshup posts every tenant to one webhook, so the tenant is resolved from
    # the destination number before any tenant context exists. Comparing digits
    # on both sides keeps "+92 300 1234567" and "923001234567" equivalent.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.whatsapp_tenant_by_phone(p_phone TEXT)
        RETURNS TABLE (
            tenant_id VARCHAR,
            is_chatbot_enabled BOOLEAN
        )
        LANGUAGE SQL
        STABLE
        SECURITY DEFINER
        SET search_path = public
        AS $func$
            SELECT wc.tenant_id, wc.is_chatbot_enabled
            FROM whatsapp_configs wc
            WHERE regexp_replace(coalesce(p_phone, ''), '[^0-9]', '', 'g') <> ''
              AND regexp_replace(wc.phone_number, '[^0-9]', '', 'g')
                  = regexp_replace(coalesce(p_phone, ''), '[^0-9]', '', 'g')
            LIMIT 1;
        $func$;
        """
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.whatsapp_tenant_by_phone(TEXT) TO PUBLIC;"
    )


def _restore_exact_phone_resolver() -> None:
    """Put back the exact-match resolver ``f1a2b3c4d5e6`` installed."""
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.whatsapp_tenant_by_phone(p_phone TEXT)
        RETURNS TABLE (
            tenant_id VARCHAR,
            is_chatbot_enabled BOOLEAN
        )
        LANGUAGE SQL
        STABLE
        SECURITY DEFINER
        SET search_path = public
        AS $func$
            SELECT wc.tenant_id, wc.is_chatbot_enabled
            FROM whatsapp_configs wc
            WHERE wc.phone_number = p_phone
            LIMIT 1;
        $func$;
        """
    )


def upgrade() -> None:
    _create_enums()

    _whatsapp_chats()
    _whatsapp_messages()
    _channel_accounts()
    _inbox_conversations()
    _inbox_messages()

    _session_window_helpers()
    _tenant_resolver()

    _apply_tenant_policy(WHATSAPP_CHATS, force=True)
    _apply_tenant_policy(WHATSAPP_MESSAGES, force=False)
    _apply_tenant_policy(CHANNEL_ACCOUNTS, force=True)
    _apply_tenant_policy(INBOX_CONVERSATIONS, force=True)
    _apply_tenant_policy(INBOX_MESSAGES, force=True)


def downgrade() -> None:
    _restore_exact_phone_resolver()

    for table in (
        INBOX_MESSAGES,
        INBOX_CONVERSATIONS,
        CHANNEL_ACCOUNTS,
        WHATSAPP_MESSAGES,
        WHATSAPP_CHATS,
    ):
        op.execute(f"DROP POLICY IF EXISTS {table}{_TENANT_POLICY_SUFFIX} ON {table};")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    op.execute(
        f"DROP TRIGGER IF EXISTS trg_inbox_conversations_session_window ON {INBOX_CONVERSATIONS};"
    )
    op.execute("DROP FUNCTION IF EXISTS public.inbox_sync_session_window();")
    op.execute("DROP FUNCTION IF EXISTS public.inbox_session_window_open(TIMESTAMPTZ);")

    op.drop_index("ix_inbox_messages_conversation_created_at", table_name=INBOX_MESSAGES)
    op.drop_index("ix_inbox_messages_lead_id", table_name=INBOX_MESSAGES)
    op.drop_index("ix_inbox_messages_conversation_id", table_name=INBOX_MESSAGES)
    op.drop_index("ix_inbox_messages_tenant_id", table_name=INBOX_MESSAGES)
    op.drop_index("uq_inbox_messages_tenant_channel_external", table_name=INBOX_MESSAGES)
    op.drop_table(INBOX_MESSAGES)

    op.drop_index("ix_inbox_conversations_tenant_starred", table_name=INBOX_CONVERSATIONS)
    op.drop_index("ix_inbox_conversations_tenant_unread", table_name=INBOX_CONVERSATIONS)
    op.drop_index(
        "ix_inbox_conversations_tenant_last_message_at", table_name=INBOX_CONVERSATIONS
    )
    op.drop_index("ix_inbox_conversations_tenant_channel", table_name=INBOX_CONVERSATIONS)
    op.drop_index(
        "ix_inbox_conversations_assigned_user_id", table_name=INBOX_CONVERSATIONS
    )
    op.drop_index("ix_inbox_conversations_lead_id", table_name=INBOX_CONVERSATIONS)
    op.drop_index("ix_inbox_conversations_tenant_id", table_name=INBOX_CONVERSATIONS)
    op.drop_table(INBOX_CONVERSATIONS)

    op.drop_index("ix_channel_accounts_tenant_status", table_name=CHANNEL_ACCOUNTS)
    op.drop_index("ix_channel_accounts_ig_business_id", table_name=CHANNEL_ACCOUNTS)
    op.drop_index("ix_channel_accounts_page_id", table_name=CHANNEL_ACCOUNTS)
    op.drop_index("ix_channel_accounts_tenant_id", table_name=CHANNEL_ACCOUNTS)
    op.drop_table(CHANNEL_ACCOUNTS)

    op.drop_index(
        "ix_whatsapp_messages_tenant_lead_created", table_name=WHATSAPP_MESSAGES
    )
    op.drop_index(
        "ix_whatsapp_messages_tenant_chat_created", table_name=WHATSAPP_MESSAGES
    )
    op.drop_index("ix_whatsapp_messages_external_id", table_name=WHATSAPP_MESSAGES)
    op.drop_index("ix_whatsapp_messages_lead_id", table_name=WHATSAPP_MESSAGES)
    op.drop_index("ix_whatsapp_messages_tenant_id", table_name=WHATSAPP_MESSAGES)
    op.drop_table(WHATSAPP_MESSAGES)

    op.drop_index(
        "ix_whatsapp_chats_tenant_last_message_at", table_name=WHATSAPP_CHATS
    )
    op.drop_index("ix_whatsapp_chats_tenant_lead_id", table_name=WHATSAPP_CHATS)
    op.drop_index("ix_whatsapp_chats_lead_id", table_name=WHATSAPP_CHATS)
    op.drop_index("ix_whatsapp_chats_tenant_id", table_name=WHATSAPP_CHATS)
    op.drop_table(WHATSAPP_CHATS)

    op.execute("DROP TYPE IF EXISTS sendertype")
    op.execute("DROP TYPE IF EXISTS messagetype")
    op.execute("DROP TYPE IF EXISTS messagedirection")

"""Add WhatsApp tables and optional Strix channel metadata columns.

Revision ID: t4u5v6w7x8y9
Revises: d5e6f7g8h9i0

Creates Gupshup per-tenant config, chat sessions, and delivery-tracked messages.

Table note: messages live in ``whatsapp_messages`` (not ``whatsapp_chat_messages``).

Media (image / document / voice / video):
- ``messagetype`` includes ``IMAGE``, ``DOCUMENT``, ``AUDIO``, ``VIDEO``.
- Voice notes map to ``AUDIO`` (Gupshup has no separate voice type).
- Media URL, MIME, filename, caption, and voice-note hints stay in
  ``metadata_json`` (JSONB), e.g.::

      {
        "media_url": "/api/v1/whatsapp/media/uploads/...",
        "content_type": "audio/ogg; codecs=opus",
        "filename": "voice.ogg",
        "caption": "...",
        "is_voice_note": true
      }

Lead history (CRM gear):
- ``whatsapp_messages.lead_id`` is denormalized from the chat for
  ``WHERE tenant_id = ? AND lead_id = ? AND created_at >= now() - interval '30 days'``
  via ``ix_whatsapp_messages_tenant_lead_created``.

``conversation_id`` / ``conversation_messages`` alterations apply only when the
Strix conversation tables already exist (still optional / deferred).

Create Date: 2026-05-25

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "t4u5v6w7x8y9"
down_revision = "d5e6f7g8h9i0"
branch_labels = None
depends_on = None


def upgrade() -> None:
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

    # Extend a pre-existing enum that was created without media values.
    op.execute("ALTER TYPE messagetype ADD VALUE IF NOT EXISTS 'AUDIO'")
    op.execute("ALTER TYPE messagetype ADD VALUE IF NOT EXISTS 'VIDEO'")

    op.create_table(
        "whatsapp_configs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("app_id", sa.String(length=100), nullable=True),
        sa.Column("api_key", sa.String(length=255), nullable=False),
        sa.Column("phone_number", sa.String(length=20), nullable=False),
        sa.Column("waba_id", sa.String(length=100), nullable=True),
        sa.Column("webhook_url", sa.String(length=512), nullable=True),
        sa.Column("is_chatbot_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("settings", JSONB, nullable=True),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"], ondelete="CASCADE"),
    )
    # One config per tenant; unique index also serves tenant_id lookups.
    op.create_index(
        "ix_whatsapp_configs_tenant_id",
        "whatsapp_configs",
        ["tenant_id"],
        unique=True,
    )
    op.create_index(
        "ix_whatsapp_configs_phone_number",
        "whatsapp_configs",
        ["phone_number"],
        unique=False,
    )

    op.create_table(
        "whatsapp_chats",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=True),
        sa.Column("session_id", sa.String(length=128), nullable=False),
        sa.Column("conversation_id", UUID(as_uuid=True), nullable=True),
        sa.Column("customer_phone", sa.String(length=20), nullable=False),
        sa.Column("customer_name", sa.String(length=255), nullable=True),
        sa.Column("is_chatbot_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("tenant_id", "customer_phone", name="uq_whatsapp_chats_tenant_customer_phone"),
        sa.UniqueConstraint("tenant_id", "session_id", name="uq_whatsapp_chats_tenant_session"),
    )
    op.create_index(
        "ix_whatsapp_chats_tenant_id",
        "whatsapp_chats",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_whatsapp_chats_lead_id",
        "whatsapp_chats",
        ["lead_id"],
        unique=False,
    )
    op.create_index(
        "ix_whatsapp_chats_tenant_lead_id",
        "whatsapp_chats",
        ["tenant_id", "lead_id"],
        unique=False,
    )
    op.create_index(
        "ix_whatsapp_chats_tenant_last_message_at",
        "whatsapp_chats",
        ["tenant_id", "last_message_at"],
        unique=False,
        postgresql_ops={"last_message_at": "DESC"},
    )

    # Optional Strix link: only when conversations table is already present.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'conversations'
            ) THEN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = 'whatsapp_chats_conversation_id_fkey'
                ) THEN
                    ALTER TABLE whatsapp_chats
                    ADD CONSTRAINT whatsapp_chats_conversation_id_fkey
                    FOREIGN KEY (conversation_id)
                    REFERENCES conversations (id)
                    ON DELETE SET NULL;
                END IF;
            END IF;
        END$$;
        """
    )

    op.execute(
        """
        CREATE TABLE whatsapp_messages (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            tenant_id VARCHAR(50) NOT NULL,
            chat_id UUID NOT NULL,
            lead_id UUID,
            direction messagedirection NOT NULL,
            message_type messagetype DEFAULT 'TEXT',
            sender_type sendertype NOT NULL,
            content TEXT NOT NULL,
            external_id VARCHAR(255),
            status VARCHAR(20) DEFAULT 'sent',
            metadata_json JSONB,
            sender_id UUID,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (id),
            FOREIGN KEY (chat_id) REFERENCES whatsapp_chats (id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id) REFERENCES tenants (tenant_id) ON DELETE CASCADE,
            FOREIGN KEY (lead_id) REFERENCES leads (id) ON DELETE SET NULL
        )
        """
    )
    op.create_index(
        "ix_whatsapp_messages_tenant_id",
        "whatsapp_messages",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_whatsapp_messages_lead_id",
        "whatsapp_messages",
        ["lead_id"],
        unique=False,
    )
    op.create_index(
        "ix_whatsapp_messages_external_id",
        "whatsapp_messages",
        ["external_id"],
        unique=False,
    )
    op.create_index(
        "ix_whatsapp_messages_tenant_chat_created",
        "whatsapp_messages",
        ["tenant_id", "chat_id", "created_at"],
        unique=False,
        postgresql_ops={"created_at": "DESC"},
    )
    # Lead gear: messages for a lead, especially recent window (e.g. last 30 days).
    # Query shape:
    #   WHERE tenant_id = ? AND lead_id = ? AND created_at >= now() - interval '30 days'
    #   ORDER BY created_at DESC
    op.create_index(
        "ix_whatsapp_messages_tenant_lead_created",
        "whatsapp_messages",
        ["tenant_id", "lead_id", "created_at"],
        unique=False,
        postgresql_ops={"created_at": "DESC"},
    )
    op.create_index(
        "ix_whatsapp_messages_tenant_type_created",
        "whatsapp_messages",
        ["tenant_id", "message_type", "created_at"],
        unique=False,
        postgresql_ops={"created_at": "DESC"},
    )

    # Optional Strix transcript columns (deferred until conversation_messages exists).
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'conversation_messages'
            ) THEN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'conversation_messages' AND column_name = 'external_id'
                ) THEN
                    ALTER TABLE conversation_messages
                    ADD COLUMN external_id VARCHAR(255);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'conversation_messages' AND column_name = 'message_type'
                ) THEN
                    ALTER TABLE conversation_messages
                    ADD COLUMN message_type VARCHAR(32);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'conversation_messages' AND column_name = 'sender_type'
                ) THEN
                    ALTER TABLE conversation_messages
                    ADD COLUMN sender_type VARCHAR(32);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'conversation_messages' AND column_name = 'delivery_status'
                ) THEN
                    ALTER TABLE conversation_messages
                    ADD COLUMN delivery_status VARCHAR(20);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM pg_indexes
                    WHERE schemaname = 'public'
                      AND indexname = 'ix_conversation_messages_external_id'
                ) THEN
                    CREATE INDEX ix_conversation_messages_external_id
                    ON conversation_messages (external_id);
                END IF;
            END IF;
        END$$;
        """
    )

    # --- RLS (tenant isolation) ---
    op.execute("ALTER TABLE whatsapp_configs ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_chats ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_messages ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_configs FORCE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_chats FORCE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_messages FORCE ROW LEVEL SECURITY;")

    op.execute("DROP POLICY IF EXISTS whatsapp_configs_isolation_policy ON whatsapp_configs;")
    op.execute(
        """
        CREATE POLICY whatsapp_configs_isolation_policy ON whatsapp_configs
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute("DROP POLICY IF EXISTS whatsapp_chats_isolation_policy ON whatsapp_chats;")
    op.execute(
        """
        CREATE POLICY whatsapp_chats_isolation_policy ON whatsapp_chats
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    op.execute("DROP POLICY IF EXISTS whatsapp_messages_isolation_policy ON whatsapp_messages;")
    op.execute(
        """
        CREATE POLICY whatsapp_messages_isolation_policy ON whatsapp_messages
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )

    op.execute("GRANT ALL ON whatsapp_configs TO postgres;")
    op.execute("GRANT ALL ON whatsapp_chats TO postgres;")
    op.execute("GRANT ALL ON whatsapp_messages TO postgres;")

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
    op.execute(
        "GRANT EXECUTE ON FUNCTION public.whatsapp_tenant_by_phone(TEXT) TO PUBLIC;"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.whatsapp_tenant_by_phone(TEXT);")

    op.execute("DROP POLICY IF EXISTS whatsapp_messages_isolation_policy ON whatsapp_messages;")
    op.execute("DROP POLICY IF EXISTS whatsapp_chats_isolation_policy ON whatsapp_chats;")
    op.execute("DROP POLICY IF EXISTS whatsapp_configs_isolation_policy ON whatsapp_configs;")

    op.execute("ALTER TABLE whatsapp_messages NO FORCE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_chats NO FORCE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_configs NO FORCE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_messages DISABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_chats DISABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE whatsapp_configs DISABLE ROW LEVEL SECURITY;")

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'conversation_messages'
            ) THEN
                DROP INDEX IF EXISTS ix_conversation_messages_external_id;
                ALTER TABLE conversation_messages DROP COLUMN IF EXISTS delivery_status;
                ALTER TABLE conversation_messages DROP COLUMN IF EXISTS sender_type;
                ALTER TABLE conversation_messages DROP COLUMN IF EXISTS message_type;
                ALTER TABLE conversation_messages DROP COLUMN IF EXISTS external_id;
            END IF;
        END$$;
        """
    )

    op.drop_index("ix_whatsapp_messages_tenant_type_created", table_name="whatsapp_messages")
    op.drop_index("ix_whatsapp_messages_tenant_lead_created", table_name="whatsapp_messages")
    op.drop_index("ix_whatsapp_messages_tenant_chat_created", table_name="whatsapp_messages")
    op.drop_index("ix_whatsapp_messages_external_id", table_name="whatsapp_messages")
    op.drop_index("ix_whatsapp_messages_lead_id", table_name="whatsapp_messages")
    op.drop_index("ix_whatsapp_messages_tenant_id", table_name="whatsapp_messages")
    op.drop_table("whatsapp_messages")

    op.drop_index("ix_whatsapp_chats_tenant_last_message_at", table_name="whatsapp_chats")
    op.drop_index("ix_whatsapp_chats_tenant_lead_id", table_name="whatsapp_chats")
    op.drop_index("ix_whatsapp_chats_lead_id", table_name="whatsapp_chats")
    op.drop_index("ix_whatsapp_chats_tenant_id", table_name="whatsapp_chats")
    op.drop_table("whatsapp_chats")

    op.drop_index("ix_whatsapp_configs_phone_number", table_name="whatsapp_configs")
    op.drop_index("ix_whatsapp_configs_tenant_id", table_name="whatsapp_configs")
    op.drop_table("whatsapp_configs")

    op.execute("DROP TYPE IF EXISTS sendertype")
    op.execute("DROP TYPE IF EXISTS messagetype")
    op.execute("DROP TYPE IF EXISTS messagedirection")

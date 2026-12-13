"""Add ``whatsapp_configs``, the per-tenant Gupshup channel credentials.

Revision ID: f1a2b3c4d5e6
Revises: e4f5a6b7c8d9
Create Date: 2026-11-13

One row per tenant holding what the WhatsApp Business channel needs:

* ``app_id`` - the Gupshup app the tenant created for its business number;
* ``api_key`` - the Gupshup API key that authorises outbound sends;
* ``phone_number`` - the business number Gupshup delivers inbound messages to;
* ``waba_id`` - the Meta WhatsApp Business Account id, kept for template work;
* ``webhook_url`` - the callback URL the tenant registers in the Gupshup console;
* ``is_chatbot_enabled`` - the tenant master switch for AI replies;
* ``settings`` - free-form bag for further vendor fields.

The tenant credentials are written from Settings -> Integrations -> WhatsApp and
read by the whatsapp service when it sends a reply, so ``api_key`` and
``phone_number`` are required (the API layer, not the database, decides when a
secret may be left unchanged on an edit).

Routing contract: Gupshup posts every tenant's inbound message to the same
callback URL, so the tenant is resolved from the destination phone number
(``whatsapp_tenant_by_phone``). ``phone_number`` is therefore unique across the
whole table, not just per tenant - two workspaces claiming one number would make
that lookup ambiguous.

RLS note: the table is tenant-isolated but deliberately NOT forced. Besides the
tenant-scoped reads, the webhook resolves a tenant from a phone number before
any tenant context exists, which is exactly the un-tenanted read path a forced
policy is meant to block. The app role also has BYPASSRLS, so the policies guard
Supabase's PostgREST roles; tenant isolation in application code comes from the
explicit ``WHERE tenant_id = ...`` filters.

The parked ``pending_versions/t4u5v6w7x8y9_add_whatsapp_tables_and_channel_metadata``
migration owns the chats/messages half of this feature and stays untouched and
unapplied; it must be reduced to those tables before it is ever promoted.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "f1a2b3c4d5e6"
down_revision = "e4f5a6b7c8d9"
branch_labels = None
depends_on = None

_TABLE = "whatsapp_configs"

# Gupshup phone numbers arrive as digits with a country code (e.g. 923001234567),
# plus signs and separators are stripped by the API layer before storing.
_PHONE_MAX_LENGTH = 20
_APP_ID_MAX_LENGTH = 100
_API_KEY_MAX_LENGTH = 255
_WEBHOOK_MAX_LENGTH = 512


def _tenant_isolation_policy() -> None:
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {_TABLE}_tenant_isolation_policy ON {_TABLE}
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column(
            "app_id",
            sa.String(length=_APP_ID_MAX_LENGTH),
            nullable=True,
            comment="Gupshup app the tenant connected (app name / app id).",
        ),
        sa.Column(
            "api_key",
            sa.String(length=_API_KEY_MAX_LENGTH),
            nullable=False,
            comment="Gupshup API key authorising outbound sends.",
        ),
        sa.Column(
            "phone_number",
            sa.String(length=_PHONE_MAX_LENGTH),
            nullable=False,
            comment="Business WhatsApp number; unique, it is how inbound messages find the tenant.",
        ),
        sa.Column(
            "waba_id",
            sa.String(length=_APP_ID_MAX_LENGTH),
            nullable=True,
            comment="Meta WhatsApp Business Account id.",
        ),
        sa.Column(
            "webhook_url",
            sa.String(length=_WEBHOOK_MAX_LENGTH),
            nullable=True,
            comment="Callback URL the tenant registers in the Gupshup console.",
        ),
        sa.Column(
            "is_chatbot_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
            comment="Tenant master switch for AI replies on WhatsApp.",
        ),
        sa.Column(
            "settings",
            JSONB,
            nullable=True,
            comment="Free-form vendor settings that do not deserve a column yet.",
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
        # One channel configuration per tenant.
        sa.UniqueConstraint("tenant_id", name="uq_whatsapp_configs_tenant_id"),
        sa.UniqueConstraint("phone_number", name="uq_whatsapp_configs_phone_number"),
        sa.CheckConstraint(
            "btrim(api_key) <> ''",
            name="ck_whatsapp_configs_api_key_not_blank",
        ),
        sa.CheckConstraint(
            "btrim(phone_number) <> ''",
            name="ck_whatsapp_configs_phone_number_not_blank",
        ),
    )

    _tenant_isolation_policy()
    op.execute(f"GRANT ALL ON {_TABLE} TO postgres;")

    # Tenant resolver used by the webhook, before any tenant context exists.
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
    op.execute(
        f"DROP POLICY IF EXISTS {_TABLE}_tenant_isolation_policy ON {_TABLE};"
    )
    op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY;")
    op.drop_table(_TABLE)

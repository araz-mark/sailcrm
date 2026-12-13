"""Add password reset tokens

Revision ID: q2r3s4t5u6v7
Revises: c4d5e6f7g8h9
Create Date: 2026-11-01

Backs the forgot-password flow in
``backend/api_gateway/src/services/auth_service.py``
(``request_password_reset`` / ``verify_reset_token`` / ``reset_password``).

Notes:
- ``token`` stores a bcrypt hash, never the raw token from the emailed link.
- ``expires_at`` / ``used_at`` are naive UTC timestamps on purpose: the service
  compares them against ``datetime.utcnow()`` in Python, so ``timestamptz``
  here would raise "can't compare offset-naive and offset-aware datetimes".
  This mirrors ``email_verification_tokens`` (e5f6a7b8c9d0).
- RLS uses ``app.current_tenant_id`` (set by ``get_db_connection(tenant_id)``).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "q2r3s4t5u6v7"
down_revision = "c4d5e6f7g8h9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "password_reset_tokens",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("user_id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("token", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_password_reset_tokens_user_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            name="fk_password_reset_tokens_tenant_id",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("token", name="uq_password_reset_tokens_token"),
    )

    # Tenant lookup in verify_reset_token (ORDER BY created_at DESC).
    op.create_index(
        "ix_password_reset_tokens_tenant_expires",
        "password_reset_tokens",
        ["tenant_id", "expires_at"],
    )
    # Bulk invalidation of a user's active tokens on request/reset.
    op.create_index(
        "ix_password_reset_tokens_user_tenant",
        "password_reset_tokens",
        ["user_id", "tenant_id"],
    )
    # Retention / cleanup sweeps.
    op.create_index(
        "ix_password_reset_tokens_expires_at",
        "password_reset_tokens",
        ["expires_at"],
    )

    op.execute("ALTER TABLE password_reset_tokens ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY password_reset_token_isolation_policy ON password_reset_tokens
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS password_reset_token_isolation_policy "
        "ON password_reset_tokens;"
    )
    op.execute("ALTER TABLE password_reset_tokens DISABLE ROW LEVEL SECURITY;")
    op.drop_index("ix_password_reset_tokens_expires_at", "password_reset_tokens")
    op.drop_index("ix_password_reset_tokens_user_tenant", "password_reset_tokens")
    op.drop_index(
        "ix_password_reset_tokens_tenant_expires", "password_reset_tokens"
    )
    op.drop_table("password_reset_tokens")

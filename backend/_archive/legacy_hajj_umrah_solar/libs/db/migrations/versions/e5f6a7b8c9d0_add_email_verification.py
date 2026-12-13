"""Add email verification support

Revision ID: e5f6a7b8c9d0
Revises: c3d4e5f6a7b8
Create Date: 2025-03-22 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


# revision identifiers, used by Alembic.
revision = 'e5f6a7b8c9d0'
down_revision = 'c3d4e5f6a7b8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """
    Add email verification support for admin accounts.

    - Add email_verified_at column to users table (nullable for backward compatibility)
    - Backfill existing users with created_at (treat as verified)
    - Create email_verification_tokens table for storing verification tokens
    """
    # Add email_verified_at to users table
    op.add_column(
        'users',
        sa.Column('email_verified_at', sa.DateTime(), nullable=True)
    )

    # Backfill existing users: treat NULL as verified (set to created_at)
    op.execute("""
        UPDATE users
        SET email_verified_at = created_at
        WHERE email_verified_at IS NULL
    """)

    # Create email_verification_tokens table
    op.create_table(
        'email_verification_tokens',
        sa.Column('id', UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', UUID(as_uuid=True), nullable=False),
        sa.Column('tenant_id', sa.String(length=50), nullable=False),
        sa.Column('token', sa.String(length=255), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('used_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(), nullable=True, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('id')
    )

    # Create indexes for fast lookups
    op.create_index(
        'idx_email_verification_tokens_user_tenant',
        'email_verification_tokens',
        ['user_id', 'tenant_id'],
        unique=False
    )
    op.create_index(
        'idx_email_verification_tokens_expires_at',
        'email_verification_tokens',
        ['expires_at'],
        unique=False
    )
    op.create_index(
        'idx_email_verification_tokens_tenant_id',
        'email_verification_tokens',
        ['tenant_id'],
        unique=False
    )

    # Add foreign key to users
    op.create_foreign_key(
        'fk_email_verification_tokens_user_id',
        'email_verification_tokens',
        'users',
        ['user_id'],
        ['id'],
        ondelete='CASCADE'
    )

    # Enable RLS on email_verification_tokens
    op.execute("ALTER TABLE email_verification_tokens ENABLE ROW LEVEL SECURITY;")

    op.execute("""
        CREATE POLICY email_verification_token_isolation_policy ON email_verification_tokens
        FOR ALL
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
        )
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
        );
    """)

    op.execute("GRANT ALL ON email_verification_tokens TO postgres;")


def downgrade() -> None:
    """Remove email verification support."""
    op.execute("DROP POLICY IF EXISTS email_verification_token_isolation_policy ON email_verification_tokens;")
    op.execute("ALTER TABLE email_verification_tokens DISABLE ROW LEVEL SECURITY;")
    op.drop_constraint('fk_email_verification_tokens_user_id', 'email_verification_tokens', type_='foreignkey')
    op.drop_index('idx_email_verification_tokens_tenant_id', table_name='email_verification_tokens')
    op.drop_index('idx_email_verification_tokens_expires_at', table_name='email_verification_tokens')
    op.drop_index('idx_email_verification_tokens_user_tenant', table_name='email_verification_tokens')
    op.drop_table('email_verification_tokens')
    op.drop_column('users', 'email_verified_at')

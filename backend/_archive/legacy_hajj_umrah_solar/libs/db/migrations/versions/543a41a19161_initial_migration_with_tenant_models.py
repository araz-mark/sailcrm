"""Initial migration with tenant models

Revision ID: 543a41a19161
Revises:
Create Date: 2025-10-30 15:01:34.779441

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = '543a41a19161'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Kept (not dropped): tenants.tenant_industry is read by the auth service
    # (DEFAULT_TENANT_INDUSTRY validation), TenantDetailResponse, and the strix
    # industry playbooks. Only the label changed for this product.
    tenant_industry_enum = postgresql.ENUM(
        'solarcompanies',
        name='tenantindustry',
        create_type=False,
    )
    tenant_industry_enum.create(op.get_bind(), checkfirst=True)

    user_role_enum = postgresql.ENUM(
        'SuperAdmin',
        'Admin',
        'sales_user',
        'support_user',
        'sales_manager',
        'support_manager',
        'accountant',
        name='userrole',
        create_type=False,
    )
    user_role_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        'tenants',
        sa.Column('tenant_id', sa.String(length=50), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column(
            'status',
            sa.Enum(
                'ACTIVE',
                'EXPIRED',
                'CANCELLED',
                'SUSPENDED',
                'PENDING',
                name='tenantstatus',
            ),
            nullable=True,
        ),
        sa.Column('tenant_industry', tenant_industry_enum, nullable=True),
        sa.Column('contact_email', sa.String(length=255), nullable=True),
        sa.Column('contact_phone', sa.String(length=50), nullable=True),
        sa.Column('contact_address', sa.String(length=255), nullable=True),
        sa.Column('logo_url', sa.String(length=255), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id'),
    )
    op.create_table(
        'tenant_subscriptions',
        sa.Column('tenant_id', sa.String(length=50), nullable=False),
        sa.Column(
            'plan',
            sa.Enum('TRIAL', 'PREMIUM', name='subscriptionplan'),
            nullable=False,
        ),
        sa.Column('expires_at', sa.DateTime(), nullable=True),
        sa.Column(
            'billing_cycle',
            sa.Enum('MONTHLY', 'YEARLY', 'LIFETIME', name='billingcycle'),
            nullable=True,
        ),
        sa.Column('auto_renew', sa.Boolean(), nullable=True),
        sa.Column('trial_ends_at', sa.DateTime(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'users',
        sa.Column('tenant_id', sa.String(length=50), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=True),
        sa.Column('role', user_role_enum, nullable=True),
        sa.Column('is_primary_admin', sa.Boolean(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=True),
        sa.Column('last_login', sa.DateTime(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('users')
    op.drop_table('tenant_subscriptions')
    op.drop_table('tenants')
    op.execute(sa.text('DROP TYPE IF EXISTS tenantindustry CASCADE'))
    op.execute(sa.text('DROP TYPE IF EXISTS userrole CASCADE'))
    op.execute(sa.text('DROP TYPE IF EXISTS billingcycle CASCADE'))
    op.execute(sa.text('DROP TYPE IF EXISTS subscriptionplan CASCADE'))
    op.execute(sa.text('DROP TYPE IF EXISTS tenantstatus CASCADE'))

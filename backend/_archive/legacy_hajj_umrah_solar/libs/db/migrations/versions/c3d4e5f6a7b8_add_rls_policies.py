"""Add Row Level Security (RLS) policies

Revision ID: c3d4e5f6a7b8
Revises: a1b2c3d4e5f6
Create Date: 2025-11-03 16:45:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3d4e5f6a7b8'
down_revision = '543a41a19161'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """
    Enable Row Level Security (RLS) and create policies for multi-tenant isolation.
    
    RLS policies ensure that users can only access data belonging to their tenant.
    The tenant context is set via the 'app.current_tenant_id' session variable.
    """
    
    # Enable RLS on all tenant-related tables
    op.execute("ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE tenant_subscriptions ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY;")
    
    # ===========================================
    # TENANTS TABLE POLICIES
    # ===========================================
    
    # Policy: Users can only see/modify their own tenant
    # For tenant creation (signup), the tenant_id in the INSERT must match the context
    # For SELECT/UPDATE/DELETE, the tenant_id must match the context
    op.execute("""
        CREATE POLICY tenant_isolation_policy ON tenants
        FOR ALL
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
        )
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
        );
    """)
    
    # ===========================================
    # TENANT_SUBSCRIPTIONS TABLE POLICIES
    # ===========================================
    
    # Policy: Users can only see subscriptions for their tenant
    op.execute("""
        CREATE POLICY tenant_subscription_isolation_policy ON tenant_subscriptions
        FOR ALL
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
        );
    """)
    
    # ===========================================
    # USERS TABLE POLICIES
    # ===========================================
    
    # Policy: Users can only see users from their tenant
    op.execute("""
        CREATE POLICY user_isolation_policy ON users
        FOR ALL
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
        );
    """)
    
    # ===========================================
    # ADMIN BYPASS POLICIES (Optional - for super admin access)
    # ===========================================
    # Note: If you need super admin access across tenants, you can add policies like:
    # 
    # op.execute("""
    #     CREATE POLICY super_admin_bypass_policy ON tenants
    #     FOR ALL
    #     TO postgres
    #     USING (true);
    # """);
    
    # Grant necessary permissions
    op.execute("GRANT ALL ON tenants TO postgres;")
    op.execute("GRANT ALL ON tenant_subscriptions TO postgres;")
    op.execute("GRANT ALL ON users TO postgres;")
    
    print("[OK] RLS policies created successfully")


def downgrade() -> None:
    """
    Drop RLS policies and disable RLS on tables.
    """
    
    # Drop policies
    op.execute("DROP POLICY IF EXISTS tenant_isolation_policy ON tenants;")
    op.execute("DROP POLICY IF EXISTS tenant_subscription_isolation_policy ON tenant_subscriptions;")
    op.execute("DROP POLICY IF EXISTS user_isolation_policy ON users;")
    
    # Disable RLS
    op.execute("ALTER TABLE tenants DISABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE tenant_subscriptions DISABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE users DISABLE ROW LEVEL SECURITY;")
    
    print("[OK] RLS policies removed successfully")


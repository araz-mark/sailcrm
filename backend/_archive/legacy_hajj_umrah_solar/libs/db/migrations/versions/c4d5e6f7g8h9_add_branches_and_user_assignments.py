"""Add branches and user branch/manager assignments.

Revision ID: c4d5e6f7g8h9
Revises: e5f6a7b8c9d0

Tenant branches with per-branch managers and team members.
Re-chained onto the auth baseline (no longer depends on internal-channel tables).

Create Date: 2026-06-17

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "c4d5e6f7g8h9"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "branches",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("address", sa.String(length=255), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'active'"),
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
        sa.UniqueConstraint("tenant_id", "name", name="uq_branches_tenant_name"),
    )

    op.create_index("ix_branches_tenant_id", "branches", ["tenant_id"])
    op.create_index(
        "ix_branches_tenant_status",
        "branches",
        ["tenant_id", "status"],
    )

    op.add_column(
        "users",
        sa.Column("branch_id", UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("manager_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_users_branch_id",
        "users",
        "branches",
        ["branch_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_users_manager_id",
        "users",
        "users",
        ["manager_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_index("ix_users_branch_id", "users", ["branch_id"])
    op.create_index("ix_users_manager_id", "users", ["manager_id"])
    op.create_index(
        "ix_users_tenant_branch_role",
        "users",
        ["tenant_id", "branch_id", "role"],
    )
    op.create_index(
        "ix_users_tenant_manager",
        "users",
        ["tenant_id", "manager_id"],
    )

    op.create_table(
        "user_manager_assignments",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("branch_id", UUID(as_uuid=True), nullable=False),
        sa.Column("manager_id", UUID(as_uuid=True), nullable=False),
        sa.Column("agent_id", UUID(as_uuid=True), nullable=False),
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
            ["branch_id"],
            ["branches.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["manager_id"],
            ["users.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["users.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("agent_id", name="uq_user_manager_assignments_agent"),
    )

    op.create_index(
        "ix_user_manager_assignments_tenant_branch",
        "user_manager_assignments",
        ["tenant_id", "branch_id"],
    )
    op.create_index(
        "ix_user_manager_assignments_manager",
        "user_manager_assignments",
        ["tenant_id", "manager_id"],
    )

    op.execute("ALTER TABLE branches ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY branches_tenant_isolation_policy ON branches
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )

    op.execute("ALTER TABLE user_manager_assignments ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY user_manager_assignments_tenant_isolation_policy
        ON user_manager_assignments
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS user_manager_assignments_tenant_isolation_policy "
        "ON user_manager_assignments;"
    )
    op.execute("ALTER TABLE user_manager_assignments DISABLE ROW LEVEL SECURITY;")
    op.drop_index("ix_user_manager_assignments_manager", "user_manager_assignments")
    op.drop_index(
        "ix_user_manager_assignments_tenant_branch",
        "user_manager_assignments",
    )
    op.drop_table("user_manager_assignments")

    op.drop_index("ix_users_tenant_manager", "users")
    op.drop_index("ix_users_tenant_branch_role", "users")
    op.drop_index("ix_users_manager_id", "users")
    op.drop_index("ix_users_branch_id", "users")
    op.drop_constraint("fk_users_manager_id", "users", type_="foreignkey")
    op.drop_constraint("fk_users_branch_id", "users", type_="foreignkey")
    op.drop_column("users", "manager_id")
    op.drop_column("users", "branch_id")

    op.execute(
        "DROP POLICY IF EXISTS branches_tenant_isolation_policy ON branches;"
    )
    op.execute("ALTER TABLE branches DISABLE ROW LEVEL SECURITY;")
    op.drop_index("ix_branches_tenant_status", "branches")
    op.drop_index("ix_branches_tenant_id", "branches")
    op.drop_table("branches")

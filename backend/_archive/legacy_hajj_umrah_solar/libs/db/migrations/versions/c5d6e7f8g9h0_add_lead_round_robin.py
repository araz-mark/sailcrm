"""Route automatically captured leads to sales users in product-wise round robin.

Revision ID: c5d6e7f8g9h0
Revises: b2c3d4e5f6a8
Create Date: 2026-11-15

Two pieces of state, one per side of the rotation:

* ``users.assignment_products`` - the catalogue categories a sales user is
  responsible for. Empty means "every product", which is what a tenant that
  never tags anybody gets: one pool, plain round robin.
* ``lead_assignment_cursors`` - where the rotation stopped last time, keyed by
  ``(tenant_id, scope)`` with ``scope`` being a product category or ``all``.
  Kept in a row of its own (and locked with ``FOR UPDATE`` on every pick) so two
  simultaneous WhatsApp first messages cannot both hand the lead to the same
  user. Deriving the last assignee from ``contacts`` instead would be a race
  whenever the two inserts commit apart.

The scope column is varchar rather than an enum: a tenant that later adds its
own product groups must not need a migration to rotate over them, and the CHECK
still keeps the five catalogue categories the only routable values.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, UUID


revision = "c5d6e7f8g9h0"
down_revision = "b2c3d4e5f6a8"
branch_labels = None
depends_on = None

# Mirrors ``ASSIGNABLE_PRODUCTS`` in the contacts service, the products
# service's ``ProductCategory`` and the sidebar's product tabs. ``custom`` and
# ``ecommerce`` lines are deliberately absent: nobody is "the ecommerce person".
_ASSIGNABLE_PRODUCTS = ("panels", "inverters", "batteries", "services", "packages")
_ALL_PRODUCTS_SCOPE = "all"


def _in_list(values: tuple[str, ...]) -> str:
    return ", ".join(repr(value) for value in values)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "assignment_products",
            ARRAY(sa.String(length=20)),
            nullable=False,
            server_default=sa.text("'{}'::varchar[]"),
            comment="Catalogue categories routed to this user; empty means all",
        ),
    )
    op.create_check_constraint(
        "ck_users_assignment_products",
        "users",
        f"assignment_products <@ ARRAY[{_in_list(_ASSIGNABLE_PRODUCTS)}]::varchar[]",
    )
    # "Who handles panels" is an array containment test on every captured lead.
    op.create_index(
        "ix_users_assignment_products",
        "users",
        ["assignment_products"],
        postgresql_using="gin",
    )

    op.create_table(
        "lead_assignment_cursors",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("scope", sa.String(length=20), nullable=False),
        sa.Column("last_assigned_user_id", UUID(as_uuid=True), nullable=True),
        sa.Column("last_assigned_at", sa.DateTime(timezone=True), nullable=True),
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
        # A user leaving must not delete the tenant's rotation; the next pick
        # simply restarts at the first candidate.
        sa.ForeignKeyConstraint(
            ["last_assigned_user_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "scope",
            name="uq_lead_assignment_cursors_tenant_scope",
        ),
        sa.CheckConstraint(
            f"scope IN ({_in_list((*_ASSIGNABLE_PRODUCTS, _ALL_PRODUCTS_SCOPE))})",
            name="ck_lead_assignment_cursors_scope",
        ),
    )

    op.create_index(
        "ix_lead_assignment_cursors_tenant",
        "lead_assignment_cursors",
        ["tenant_id"],
    )

    op.execute("ALTER TABLE lead_assignment_cursors ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY lead_assignment_cursors_tenant_isolation_policy
        ON lead_assignment_cursors
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    # Every statement on this table is scoped by a resolved tenant_id, so forcing
    # the policy can never hide a row the rotation legitimately needs.
    op.execute("ALTER TABLE lead_assignment_cursors FORCE ROW LEVEL SECURITY;")


def downgrade() -> None:
    op.execute("ALTER TABLE lead_assignment_cursors NO FORCE ROW LEVEL SECURITY;")
    op.execute(
        "DROP POLICY IF EXISTS lead_assignment_cursors_tenant_isolation_policy "
        "ON lead_assignment_cursors;"
    )
    op.execute("ALTER TABLE lead_assignment_cursors DISABLE ROW LEVEL SECURITY;")
    op.drop_index(
        "ix_lead_assignment_cursors_tenant",
        table_name="lead_assignment_cursors",
    )
    op.drop_table("lead_assignment_cursors")

    op.drop_index("ix_users_assignment_products", table_name="users")
    op.drop_constraint("ck_users_assignment_products", "users", type_="check")
    op.drop_column("users", "assignment_products")

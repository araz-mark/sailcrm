"""Align lead_notes with the notes microservice schema.

Revision ID: x8y9z0a1b2c3
Revises: w7x8y9z0a1b2

``lead_notes`` already exists from ``a3b4c5d6e7f8`` with a ``note`` column.
The dedicated notes service expects ``body`` + ``updated_by`` and tenant RLS.
This revision aligns the table (or creates it if missing) without promoting
the deprecated ``a1b2c3d4e5n6`` script.

Create Date: 2026-08-10
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy import inspect


revision = "x8y9z0a1b2c3"
down_revision = "w7x8y9z0a1b2"
branch_labels = None
depends_on = None


def _create_lead_notes_table() -> None:
    op.create_table(
        "lead_notes",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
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
            ["leads.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_lead_notes_tenant_id", "lead_notes", ["tenant_id"])
    op.create_index("ix_lead_notes_lead_id", "lead_notes", ["lead_id"])
    op.create_index(
        "ix_lead_notes_tenant_lead",
        "lead_notes",
        ["tenant_id", "lead_id"],
    )
    op.create_index(
        "ix_lead_notes_tenant_created_at",
        "lead_notes",
        ["tenant_id", "created_at"],
    )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    if "lead_notes" not in tables:
        _create_lead_notes_table()
    else:
        columns = {column["name"] for column in inspector.get_columns("lead_notes")}

        if "note" in columns and "body" not in columns:
            op.alter_column(
                "lead_notes",
                "note",
                new_column_name="body",
                existing_type=sa.Text(),
                existing_nullable=False,
            )
            columns.discard("note")
            columns.add("body")

        if "body" not in columns:
            op.add_column("lead_notes", sa.Column("body", sa.Text(), nullable=True))
            op.execute(
                "UPDATE lead_notes SET body = COALESCE(body, '') WHERE body IS NULL"
            )
            op.alter_column("lead_notes", "body", nullable=False)

        if "updated_by" not in columns:
            op.add_column(
                "lead_notes",
                sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
            )
            op.create_foreign_key(
                "fk_lead_notes_updated_by_users",
                "lead_notes",
                "users",
                ["updated_by"],
                ["id"],
                ondelete="SET NULL",
            )

    op.execute("ALTER TABLE lead_notes ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE lead_notes FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        DROP POLICY IF EXISTS lead_notes_tenant_isolation_policy ON lead_notes;
        """
    )
    op.execute(
        """
        CREATE POLICY lead_notes_tenant_isolation_policy ON lead_notes
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS lead_notes_tenant_isolation_policy ON lead_notes;"
    )
    op.execute("ALTER TABLE lead_notes NO FORCE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE lead_notes DISABLE ROW LEVEL SECURITY;")

    bind = op.get_bind()
    inspector = inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("lead_notes")}

    if "updated_by" in columns:
        op.drop_constraint(
            "fk_lead_notes_updated_by_users",
            "lead_notes",
            type_="foreignkey",
        )
        op.drop_column("lead_notes", "updated_by")

    if "body" in columns and "note" not in columns:
        op.alter_column(
            "lead_notes",
            "body",
            new_column_name="note",
            existing_type=sa.Text(),
            existing_nullable=False,
        )

"""Add the internal notes written against a tenant contact.

Revision ID: d9e0f1a2b3c4
Revises: b8c9d0e1f2a3
Create Date: 2026-11-12

The contact drawer keeps the short ``contacts.notes`` column for the "context for
the next follow-up" line; these are the longer internal notes the notes drawer
lists. Each row keeps its author and both timestamps, because "who wrote this and
when" is the whole point of an internal note.

``color`` and ``pinned`` are presentation, but they are stored next to the row
rather than in the browser: two people looking at the same lead must see the same
highlighted note. The palette is a CHECK list so a typo cannot invent a colour;
it mirrors ``NOTE_COLORS`` in ``backend/services/notes/src/domain/constants.py``.

The park ``lead_notes`` table in ``pending_versions`` belongs to the unapplied
lead-service chain and is not reused: contacts replaced leads, so a note points
at ``contacts.id``.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "d9e0f1a2b3c4"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None

_TABLE = "contact_notes"

# Mirrors the frontend's colour swatches and the API's literal type.
_NOTE_COLORS = (
    "yellow",
    "green",
    "blue",
    "grey",
    "teal",
    "pink",
    "orange",
    "red",
    "purple",
    "cyan",
)

_TITLE_MAX_LENGTH = 120
_COLOR_MAX_LENGTH = 20


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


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
            "contact_id",
            UUID(as_uuid=True),
            nullable=False,
            comment="Contact the note is written against.",
        ),
        sa.Column(
            "title",
            sa.String(length=_TITLE_MAX_LENGTH),
            nullable=True,
            comment="Optional heading; the body alone is a valid note.",
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "color",
            sa.String(length=_COLOR_MAX_LENGTH),
            nullable=False,
            server_default=sa.text("'yellow'"),
            comment="Card highlight, one of the palette keys the drawer offers.",
        ),
        sa.Column(
            "pinned",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
            comment="Pinned notes sort above the rest for everyone in the tenant.",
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
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"],
            ["contacts.id"],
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
        sa.CheckConstraint("btrim(body) <> ''", name="ck_contact_notes_body_not_blank"),
        sa.CheckConstraint(
            "title IS NULL OR btrim(title) <> ''",
            name="ck_contact_notes_title_not_blank",
        ),
        sa.CheckConstraint(
            _in_list("color", _NOTE_COLORS),
            name="ck_contact_notes_color",
        ),
    )

    # The drawer reads one contact at a time, newest first, pinned first.
    op.create_index(
        "ix_contact_notes_tenant_contact",
        _TABLE,
        ["tenant_id", "contact_id", "pinned", "created_at"],
    )

    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {_TABLE}_tenant_isolation_policy ON {_TABLE}
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    # Every read goes through a resolved tenant_id, so forcing the policy cannot
    # hide a legitimate row.
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY;")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"DROP POLICY IF EXISTS {_TABLE}_tenant_isolation_policy ON {_TABLE};")
    op.execute(f"ALTER TABLE {_TABLE} DISABLE ROW LEVEL SECURITY;")
    op.drop_index("ix_contact_notes_tenant_contact", table_name=_TABLE)
    op.drop_table(_TABLE)

"""Add work_item_responses table for work item collaboration history

Revision ID: a6b7c8d9e0f1
Revises: f5a6b7c8d9e0
Create Date: 2026-08-04

Communication timeline for a Work Item (messages, notes, status/price
updates, attachments, system events). price_snapshot is historical only —
source of truth remains package_components.

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID


revision = "a6b7c8d9e0f1"
down_revision = "f5a6b7c8d9e0"
branch_labels = None
depends_on = None

RESPONSES_TABLE = "work_item_responses"

RESPONSES_ENUMS = ("work_item_response_type",)


def _create_enum(name: str, values: list[str]) -> postgresql.ENUM:
    enum_type = postgresql.ENUM(*values, name=name, create_type=False)
    enum_type.create(op.get_bind(), checkfirst=True)
    return enum_type


def upgrade() -> None:
    response_type = _create_enum(
        "work_item_response_type",
        [
            "message",
            "internal_note",
            "status_update",
            "attachment",
            "vendor_update",
            "booking_confirmation",
            "price_update",
            "system",
        ],
    )

    op.create_table(
        RESPONSES_TABLE,
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("work_item_id", UUID(as_uuid=True), nullable=False),
        sa.Column("response_type", response_type, nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("attachment_name", sa.String(length=255), nullable=True),
        sa.Column("attachment_url", sa.Text(), nullable=True),
        sa.Column("attachment_type", sa.String(length=100), nullable=True),
        sa.Column("status_before", sa.String(length=50), nullable=True),
        sa.Column("status_after", sa.String(length=50), nullable=True),
        sa.Column(
            "price_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "is_visible_to_sales",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
        sa.Column(
            "is_system_generated",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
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
            ["work_item_id"],
            ["work_items.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="SET NULL",
        ),
    )

    op.create_index(
        "ix_work_item_responses_tenant_id",
        RESPONSES_TABLE,
        ["tenant_id"],
    )
    op.create_index(
        "ix_work_item_responses_work_item_id",
        RESPONSES_TABLE,
        ["work_item_id"],
    )
    op.create_index(
        "ix_work_item_responses_response_type",
        RESPONSES_TABLE,
        ["response_type"],
    )
    op.create_index(
        "ix_work_item_responses_created_by",
        RESPONSES_TABLE,
        ["created_by"],
    )
    op.create_index(
        "ix_work_item_responses_is_system_generated",
        RESPONSES_TABLE,
        ["is_system_generated"],
    )
    op.create_index(
        "ix_work_item_responses_created_at",
        RESPONSES_TABLE,
        ["created_at"],
    )
    op.create_index(
        "ix_work_item_responses_tenant_work_item",
        RESPONSES_TABLE,
        ["tenant_id", "work_item_id"],
    )
    op.create_index(
        "ix_work_item_responses_work_item_created_at",
        RESPONSES_TABLE,
        ["work_item_id", "created_at"],
    )
    op.create_index(
        "ix_work_item_responses_tenant_created_at",
        RESPONSES_TABLE,
        ["tenant_id", "created_at"],
        postgresql_ops={"created_at": "DESC"},
    )
    op.create_index(
        "ix_work_item_responses_tenant_response_type",
        RESPONSES_TABLE,
        ["tenant_id", "response_type"],
    )

    op.execute(f"ALTER TABLE {RESPONSES_TABLE} ENABLE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {RESPONSES_TABLE}_tenant_isolation_policy
        ON {RESPONSES_TABLE}
        FOR ALL
        USING (
            tenant_id = current_setting('app.current_tenant_id', true)
        )
        WITH CHECK (
            tenant_id = current_setting('app.current_tenant_id', true)
        );
        """
    )
    op.execute(f"GRANT ALL ON {RESPONSES_TABLE} TO postgres;")


def downgrade() -> None:
    op.execute(
        f"DROP POLICY IF EXISTS {RESPONSES_TABLE}_tenant_isolation_policy "
        f"ON {RESPONSES_TABLE};"
    )
    op.execute(f"ALTER TABLE {RESPONSES_TABLE} DISABLE ROW LEVEL SECURITY;")

    op.drop_index(
        "ix_work_item_responses_tenant_response_type",
        table_name=RESPONSES_TABLE,
    )
    op.drop_index(
        "ix_work_item_responses_tenant_created_at",
        table_name=RESPONSES_TABLE,
    )
    op.drop_index(
        "ix_work_item_responses_work_item_created_at",
        table_name=RESPONSES_TABLE,
    )
    op.drop_index(
        "ix_work_item_responses_tenant_work_item",
        table_name=RESPONSES_TABLE,
    )
    op.drop_index(
        "ix_work_item_responses_created_at",
        table_name=RESPONSES_TABLE,
    )
    op.drop_index(
        "ix_work_item_responses_is_system_generated",
        table_name=RESPONSES_TABLE,
    )
    op.drop_index(
        "ix_work_item_responses_created_by",
        table_name=RESPONSES_TABLE,
    )
    op.drop_index(
        "ix_work_item_responses_response_type",
        table_name=RESPONSES_TABLE,
    )
    op.drop_index(
        "ix_work_item_responses_work_item_id",
        table_name=RESPONSES_TABLE,
    )
    op.drop_index(
        "ix_work_item_responses_tenant_id",
        table_name=RESPONSES_TABLE,
    )
    op.drop_table(RESPONSES_TABLE)

    for enum_name in RESPONSES_ENUMS:
        op.execute(sa.text(f"DROP TYPE IF EXISTS {enum_name}"))

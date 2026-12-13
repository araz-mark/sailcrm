"""Link quotations to standalone ziyarat inquiries.

Revision ID: v3w4x5y6z7a8
Revises: u2v3w4x5y6z7

Package option, flight, visa, and transport request remain optional.
Ziyarat leads persist quotations against ``lead_ziyarat_requests``.

Create Date: 2026-09-06
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "v3w4x5y6z7a8"
down_revision = "u2v3w4x5y6z7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "quotations",
        sa.Column("ziyarat_request_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_quotations_ziyarat_request_id",
        "quotations",
        "lead_ziyarat_requests",
        ["ziyarat_request_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_quotations_tenant_ziyarat_request",
        "quotations",
        ["tenant_id", "ziyarat_request_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_quotations_tenant_ziyarat_request", table_name="quotations")
    op.drop_constraint(
        "fk_quotations_ziyarat_request_id",
        "quotations",
        type_="foreignkey",
    )
    op.drop_column("quotations", "ziyarat_request_id")

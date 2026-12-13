"""Link quotations to standalone flight inquiries.

Revision ID: o6p7q8r9s0t1
Revises: n5o6p7q8r9s0

Package option remains optional. Flight leads persist quotations against
``lead_flight_requests`` instead of package workspace tables.

Create Date: 2026-09-05
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "o6p7q8r9s0t1"
down_revision = "n5o6p7q8r9s0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "quotations",
        sa.Column("flight_request_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_quotations_flight_request_id",
        "quotations",
        "lead_flight_requests",
        ["flight_request_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_quotations_tenant_flight_request",
        "quotations",
        ["tenant_id", "flight_request_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_quotations_tenant_flight_request", table_name="quotations")
    op.drop_constraint(
        "fk_quotations_flight_request_id",
        "quotations",
        type_="foreignkey",
    )
    op.drop_column("quotations", "flight_request_id")

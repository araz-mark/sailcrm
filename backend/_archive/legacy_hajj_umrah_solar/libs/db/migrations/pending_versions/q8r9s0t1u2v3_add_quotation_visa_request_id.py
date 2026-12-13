"""Link quotations to standalone visa inquiries.

Revision ID: q8r9s0t1u2v3
Revises: p7q8r9s0t1u2

Package option and flight request remain optional. Visa leads persist
quotations against ``lead_visa_requests``.

Create Date: 2026-09-05
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "q8r9s0t1u2v3"
down_revision = "p7q8r9s0t1u2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "quotations",
        sa.Column("visa_request_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_quotations_visa_request_id",
        "quotations",
        "lead_visa_requests",
        ["visa_request_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_quotations_tenant_visa_request",
        "quotations",
        ["tenant_id", "visa_request_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_quotations_tenant_visa_request", table_name="quotations")
    op.drop_constraint(
        "fk_quotations_visa_request_id",
        "quotations",
        type_="foreignkey",
    )
    op.drop_column("quotations", "visa_request_id")

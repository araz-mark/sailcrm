"""Freeze WhatsApp FX on quotations and allow catalog package lines.

Revision ID: g0h1i2j3k4l5
Revises: f9a0b1c2d3e4

- quotations.display_currency: tenant WhatsApp currency at freeze
- quotations.conversion_rates: frozen 1 source = N display rates
- quotation_line_type / quotation_line_subtype gain package / umrah_package

Create Date: 2026-09-11
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "g0h1i2j3k4l5"
down_revision = "f9a0b1c2d3e4"
branch_labels = None
depends_on = None

_EMPTY_OBJECT = sa.text("'{}'::jsonb")


def upgrade() -> None:
    op.execute("ALTER TYPE quotation_line_type ADD VALUE IF NOT EXISTS 'package'")
    op.execute(
        "ALTER TYPE quotation_line_subtype ADD VALUE IF NOT EXISTS 'umrah_package'"
    )
    op.add_column(
        "quotations",
        sa.Column(
            "display_currency",
            sa.String(length=3),
            nullable=False,
            server_default="SAR",
        ),
    )
    op.add_column(
        "quotations",
        sa.Column(
            "conversion_rates",
            JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=_EMPTY_OBJECT,
        ),
    )
    op.execute("UPDATE quotations SET display_currency = UPPER(currency) WHERE currency IS NOT NULL")


def downgrade() -> None:
    op.drop_column("quotations", "conversion_rates")
    op.drop_column("quotations", "display_currency")

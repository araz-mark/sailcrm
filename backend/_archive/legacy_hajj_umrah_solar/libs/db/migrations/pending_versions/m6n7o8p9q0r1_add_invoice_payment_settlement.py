"""Add settlement FX columns on invoice payments and backfill ledger rows.

Revision ID: m6n7o8p9q0r1
Revises: l5m6n7o8p9q0

Stores per-payment bank/vendor exchange rates separately from quotation rates.
Ledger entries are re-posted in the tenant share (functional) currency.

Create Date: 2026-09-17
"""

from alembic import op
import sqlalchemy as sa


revision = "m6n7o8p9q0r1"
down_revision = "l5m6n7o8p9q0"
branch_labels = None
depends_on = None

PAYMENTS = "invoice_payments"
LEDGER = "ledger_entries"


def upgrade() -> None:
    op.add_column(
        PAYMENTS,
        sa.Column("settlement_currency", sa.String(length=3), nullable=True),
    )
    op.add_column(
        PAYMENTS,
        sa.Column(
            "exchange_rate",
            sa.Numeric(18, 8),
            nullable=True,
        ),
    )
    op.add_column(
        PAYMENTS,
        sa.Column(
            "ledger_amount",
            sa.Numeric(14, 2),
            nullable=True,
        ),
    )

    # Same-currency payments: ledger mirrors invoice amount.
    op.execute(
        f"""
        UPDATE {PAYMENTS} p
        SET
            settlement_currency = UPPER(i.currency),
            exchange_rate = 1,
            ledger_amount = p.amount
        FROM invoices i
        WHERE i.id = p.invoice_id
          AND i.tenant_id = p.tenant_id
          AND p.ledger_amount IS NULL;
        """
    )

    # Cross-currency vendor/client rows: use frozen quotation rate when available.
    op.execute(
        f"""
        UPDATE {PAYMENTS} p
        SET
            settlement_currency = UPPER(
                COALESCE(
                    NULLIF(TRIM(tcs.default_share_currency), ''),
                    NULLIF(TRIM(tcs.base_currency), ''),
                    'PKR'
                )
            ),
            exchange_rate = (
                NULLIF(
                    TRIM(
                        COALESCE(
                            q.conversion_rates ->> UPPER(
                                COALESCE(
                                    NULLIF(TRIM(tcs.default_share_currency), ''),
                                    NULLIF(TRIM(tcs.base_currency), ''),
                                    'PKR'
                                )
                            ),
                            ''
                        )
                    ),
                    ''
                )::numeric
            ),
            ledger_amount = ROUND(
                p.amount * (
                    NULLIF(
                        TRIM(
                            COALESCE(
                                q.conversion_rates ->> UPPER(
                                    COALESCE(
                                        NULLIF(TRIM(tcs.default_share_currency), ''),
                                        NULLIF(TRIM(tcs.base_currency), ''),
                                        'PKR'
                                    )
                                ),
                                ''
                            )
                        ),
                        ''
                    )::numeric
                ),
                2
            )
        FROM invoices i
        JOIN quotations q
          ON q.id = i.quotation_id
         AND q.tenant_id = i.tenant_id
        LEFT JOIN tenant_company_settings tcs
          ON tcs.tenant_id = i.tenant_id
        WHERE i.id = p.invoice_id
          AND i.tenant_id = p.tenant_id
          AND p.ledger_amount IS NULL
          AND UPPER(i.currency) <> UPPER(
                COALESCE(
                    NULLIF(TRIM(tcs.default_share_currency), ''),
                    NULLIF(TRIM(tcs.base_currency), ''),
                    'PKR'
                )
            )
          AND NULLIF(
                TRIM(
                    COALESCE(
                        q.conversion_rates ->> UPPER(
                            COALESCE(
                                NULLIF(TRIM(tcs.default_share_currency), ''),
                                NULLIF(TRIM(tcs.base_currency), ''),
                                'PKR'
                            )
                        ),
                        ''
                    )
                ),
                ''
            ) IS NOT NULL;
        """
    )

    # Fallback: leave ledger_amount NULL only when no rate; copy invoice amount for safety.
    op.execute(
        f"""
        UPDATE {PAYMENTS} p
        SET
            settlement_currency = UPPER(i.currency),
            exchange_rate = 1,
            ledger_amount = p.amount
        FROM invoices i
        WHERE i.id = p.invoice_id
          AND i.tenant_id = p.tenant_id
          AND p.ledger_amount IS NULL;
        """
    )

    op.execute(
        f"""
        UPDATE {LEDGER} le
        SET
            amount = p.ledger_amount,
            currency = p.settlement_currency
        FROM {PAYMENTS} p
        WHERE le.source_id = p.id
          AND le.tenant_id = p.tenant_id
          AND le.source_type IN ('customer_payment', 'vendor_payment', 'refund')
          AND p.ledger_amount IS NOT NULL
          AND p.settlement_currency IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE {LEDGER} le
        SET
            amount = p.amount,
            currency = i.currency
        FROM {PAYMENTS} p
        JOIN invoices i
          ON i.id = p.invoice_id
         AND i.tenant_id = p.tenant_id
        WHERE le.source_id = p.id
          AND le.tenant_id = p.tenant_id
          AND le.source_type IN ('customer_payment', 'vendor_payment', 'refund');
        """
    )
    op.drop_column(PAYMENTS, "ledger_amount")
    op.drop_column(PAYMENTS, "exchange_rate")
    op.drop_column(PAYMENTS, "settlement_currency")

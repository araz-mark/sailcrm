"""Backfill ``contacts.sale_at`` for the leads already parked in the sale stage.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-11-08

The stamp was only written when the target row of ``lead_pipeline_stages`` had
``is_sale_stage`` set, and a tenant reaches the sale stage by naming it "Sale"
rather than by flipping the trophy toggle in Settings. Every deal moved into
that stage before the contacts service honoured the name therefore kept
``sale_at`` null, which is why a won lead showed a close date but no sale date.

This stamps the leads sitting in a sale stage right now, so sales reporting sees
the ones already won instead of only the ones moved from here on. The stage is
resolved exactly like the service does it: named "Sale", or flagged
``is_sale_stage``. The moment is read from the row, best first - ``closed_at``
when the lead was also marked closed, then ``updated_at`` (when the card was
last moved) and finally ``created_at``.

A stage rename does not lose these rows: ``contacts.stage_id`` points at the
stage row itself, so the join survives it.
"""

from alembic import op


revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


# Keep in step with ``SALE_STAGE_NAME`` and ``_stage_is_sale`` in
# backend/services/contacts/src/services/contact_service.py.
_SALE_STAGE_PREDICATE = "s.is_sale_stage OR lower(btrim(s.name)) = 'sale'"

_BACKFILL_SQL = f"""
UPDATE contacts c
SET sale_at = COALESCE(c.closed_at, c.updated_at, c.created_at)
FROM lead_pipeline_stages s
WHERE s.id = c.stage_id
  AND s.tenant_id = c.tenant_id
  AND ({_SALE_STAGE_PREDICATE})
  AND c.sale_at IS NULL
  AND c.deleted_at IS NULL;
"""

# Only the rows this revision stamped are cleared again: the fingerprint is that
# sale_at still equals the moment it was derived from. A lead saved since then
# keeps its stamp rather than losing a real sale date.
_REVERT_SQL = f"""
UPDATE contacts c
SET sale_at = NULL
FROM lead_pipeline_stages s
WHERE s.id = c.stage_id
  AND s.tenant_id = c.tenant_id
  AND ({_SALE_STAGE_PREDICATE})
  AND c.sale_at = COALESCE(c.closed_at, c.updated_at, c.created_at);
"""


def upgrade() -> None:
    op.execute(_BACKFILL_SQL)


def downgrade() -> None:
    op.execute(_REVERT_SQL)

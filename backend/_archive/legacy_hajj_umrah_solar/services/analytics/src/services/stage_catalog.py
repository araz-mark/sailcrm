"""The tenant's pipeline vocabulary, resolved once per report.

Both aggregates in this service — the dashboard summary and the lead report —
have to answer the same two questions before they can count anything:

* which stage means "sold", and
* which stage means "lost".

The answer is tenant data, not a constant: ``lead_pipeline_stages`` is edited
from Settings, and a tenant labels its stages however it likes. The resolution
lives here so the two reports cannot drift apart, and it is mirrored on the
write side by ``contact_service._stage_is_sale`` — the rule that stamps
``contacts.sale_at`` — so a stage the service calls "sale" is also the stage the
reports count as one.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

from psycopg import AsyncCursor

from backend.services.analytics.src.domain.constants import (
    LOST_STAGE_NAME,
    SALE_STAGE_NAME,
)

STAGES_TABLE = "lead_pipeline_stages"

# Read-only join target owned by the settings service; this service needs the
# flag and the order, not the stage's editable fields.
STAGES_SQL = f"""
    SELECT id, name, is_sale_stage
    FROM {STAGES_TABLE}
    WHERE tenant_id = %s
    ORDER BY position, lower(name)
"""


async def load_stages(cur: AsyncCursor, tenant_id: str) -> list[Mapping[str, Any]]:
    """Return the tenant's stages in pipeline order (read-only join target)."""
    await cur.execute(STAGES_SQL, (tenant_id,))
    return [dict(row) for row in await cur.fetchall()]


def stage_id_named(
    stages: Sequence[Mapping[str, Any]],
    name: str,
) -> Optional[str]:
    """Return the id of the tenant's stage called *name*, if it has one."""
    for stage in stages:
        if str(stage["name"]).strip().lower() == name:
            return str(stage["id"])
    return None


def sale_stage_id(stages: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """The stage that means "sold".

    The name wins because that is the vocabulary the team reads on the board; a
    stage flagged as a sale stage is the fallback for a tenant whose sale stage
    is called something else, such as "Won - Financing".
    """
    named = stage_id_named(stages, SALE_STAGE_NAME)
    if named is not None:
        return named

    for stage in stages:
        if stage["is_sale_stage"]:
            return str(stage["id"])
    return None


def lost_stage_id(stages: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """The stage that means "lost", when the tenant drew one.

    A tenant on the plain Open/Closed flow has no such stage; the reports then
    treat every lead closed outside the Sale stage as lost instead, which is why
    the callers accept ``None`` here.
    """
    return stage_id_named(stages, LOST_STAGE_NAME)

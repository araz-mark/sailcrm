"""Dashboard aggregation over a tenant's leads.

One read model, because the screen has to be internally consistent: the "Active"
card and the total of the open rows in the funnel underneath it describe the same
leads, and the only way to guarantee that is to count them in one place.

Every figure comes from ``contacts`` — the table the Contacts screen writes — so
the dashboard can never disagree with the board. Which stage means "sold" and
which means "lost" is the tenant's own vocabulary, so both are resolved by name
from ``lead_pipeline_stages`` and then matched against ``contacts.stage_id``.

Each card is dated by the moment the lead reached the state it counts:

* ``created_at`` — when the lead arrived (New Leads, and the base for every
  funnel share).
* sale — when it became a sale (Sale). ``sale_at`` is stamped by the Contacts
  service only when the tenant flagged the stage as a sale stage, so the
  fallback chain ``sale_at -> closed_at -> created_at`` keeps a lead sitting in
  the Sale stage counted even while that toggle is off.
* ``closed_at`` — when it was lost, falling back to ``created_at`` for a lead
  parked in the Lost stage that was never closed.

Raw SQL lives in the named statement builders below; the queries here are
aggregations over four indexes and cannot be expressed more clearly in an ORM.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from backend.libs.common.exceptions import DatabaseException
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.analytics.src.domain.constants import (
    LEAD_STATUS_OPEN,
    LOST_STAGE_NAME,
    PERCENT_OF_CREATED_LEADS,
    UNASSIGNED_BUCKET_KEY,
    UNASSIGNED_BUCKET_NAME,
)
from backend.services.analytics.src.domain.models import (
    DashboardMetrics,
    DashboardSummary,
    DateWindow,
    FunnelRow,
    MetricCounts,
)
from backend.services.analytics.src.services.stage_catalog import (
    load_stages as _load_stages,
)
from backend.services.analytics.src.services.stage_catalog import (
    sale_stage_id as _sale_stage_id,
)
from backend.services.analytics.src.services.stage_catalog import (
    stage_id_named as _stage_id_named,
)

logger = get_logger(__name__)

_CONTACTS_TABLE = "contacts"

# A lead parked in the Sale stage has no sale_at until the tenant flips the
# "sale stage" toggle in Settings; the fallbacks keep the card honest meanwhile.
_SALE_MOMENT_SQL = "COALESCE(c.sale_at, c.closed_at, c.created_at)"
_LOST_MOMENT_SQL = "COALESCE(c.closed_at, c.created_at)"

# A tenant with a stage called "Lost" reports losses by stage. One without that
# stage (the plain Open/Closed flow) reports every closed lead that did not end
# in the Sale stage instead, so the card is not permanently empty.
_LOST_SCOPE_SQL = """
    (
        (p.lost_by_stage AND c.stage_id = p.lost_stage_id)
        OR (
            NOT p.lost_by_stage
            AND c.closed_at IS NOT NULL
            AND c.stage_id IS DISTINCT FROM p.sale_stage_id
        )
    )
"""

# Every bound is declared once in the CTE: the cards and their deltas are
# filtered counts over the same tenant scan, so they must describe one instant.
# ``scope_user_ids`` is the caller's role scope: NULL reads the whole tenant
# (admin), a list reads only the leads assigned to those users.
_METRICS_SQL = f"""
    WITH params AS (
        SELECT
            %s::timestamptz AS previous_start,
            %s::timestamptz AS current_start,
            %s::timestamptz AS current_end,
            %s::uuid AS sale_stage_id,
            %s::uuid AS lost_stage_id,
            %s::text AS open_status,
            %s::boolean AS lost_by_stage,
            %s::uuid[] AS scope_user_ids
    )
    SELECT
        COUNT(*) FILTER (WHERE c.status = p.open_status) AS active,
        COUNT(*) FILTER (
            WHERE c.created_at >= p.current_start
              AND c.created_at <= p.current_end
        ) AS new_leads,
        COUNT(*) FILTER (
            WHERE c.created_at >= p.previous_start
              AND c.created_at < p.current_start
        ) AS previous_new_leads,
        COUNT(*) FILTER (
            WHERE c.stage_id = p.sale_stage_id
              AND {_SALE_MOMENT_SQL} >= p.current_start
              AND {_SALE_MOMENT_SQL} <= p.current_end
        ) AS sales,
        COUNT(*) FILTER (
            WHERE c.stage_id = p.sale_stage_id
              AND {_SALE_MOMENT_SQL} >= p.previous_start
              AND {_SALE_MOMENT_SQL} < p.current_start
        ) AS previous_sales,
        COUNT(*) FILTER (
            WHERE {_LOST_SCOPE_SQL}
              AND {_LOST_MOMENT_SQL} >= p.current_start
              AND {_LOST_MOMENT_SQL} <= p.current_end
        ) AS lost,
        COUNT(*) FILTER (
            WHERE {_LOST_SCOPE_SQL}
              AND {_LOST_MOMENT_SQL} >= p.previous_start
              AND {_LOST_MOMENT_SQL} < p.current_start
        ) AS previous_lost
    FROM {_CONTACTS_TABLE} c
    CROSS JOIN params p
    WHERE c.tenant_id = %s
      AND c.deleted_at IS NULL
      AND (p.scope_user_ids IS NULL OR c.assigned_user_id = ANY(p.scope_user_ids))
"""

# Open leads per stage. Leads with no stage fall into the ``open`` bucket so the
# funnel still accounts for them; dropping them would make the funnel total
# smaller than the Active card sitting directly above it.
_FUNNEL_SQL = f"""
    SELECT COALESCE(c.stage_id::text, %s) AS bucket_key,
           COUNT(*)::int AS lead_count
    FROM {_CONTACTS_TABLE} c
    WHERE c.tenant_id = %s
      AND c.deleted_at IS NULL
      AND c.status = %s
      AND (%s::uuid[] IS NULL OR c.assigned_user_id = ANY(%s::uuid[]))
    GROUP BY 1
"""


def _counts(row: Optional[Mapping[str, Any]], current: str, previous: str) -> MetricCounts:
    """Read one metric and its previous-window counterpart out of a result row."""
    if row is None:
        return MetricCounts()
    return MetricCounts(
        current=int(row[current] or 0),
        previous=int(row[previous] or 0),
    )


def _funnel_rows(
    stage_rows: Sequence[Mapping[str, Any]],
    count_rows: Sequence[Mapping[str, Any]],
    *,
    lost_stage_id: Optional[str],
    lost_count: int,
) -> tuple[FunnelRow, ...]:
    """Lay the funnel out in pipeline order.

    Stage rows hold their open leads, except the Lost stage row: that one reports
    the leads lost in the selected range, because a lost lead has left the open
    funnel and would otherwise always read zero.

    Leftover buckets are leads with no stage at all; they are sorted by key so
    two calls with the same data always return the same payload.
    """
    counts = {str(row["bucket_key"]): int(row["lead_count"]) for row in count_rows}

    rows: list[FunnelRow] = []
    for stage in stage_rows:
        key = str(stage["id"])
        if key == lost_stage_id:
            rows.append(
                FunnelRow(
                    key=key,
                    name=str(stage["name"]),
                    count=lost_count,
                    percent_of=PERCENT_OF_CREATED_LEADS,
                )
            )
            continue
        rows.append(
            FunnelRow(key=key, name=str(stage["name"]), count=counts.pop(key, 0))
        )

    rows.extend(
        FunnelRow(
            key=key,
            name=UNASSIGNED_BUCKET_NAME if key == UNASSIGNED_BUCKET_KEY else key,
            count=counts[key],
        )
        for key in sorted(counts)
    )
    return tuple(rows)


class AnalyticService:
    """Tenant-scoped dashboard metrics."""

    async def get_dashboard_summary(
        self,
        tenant_id: str,
        window: DateWindow,
        visible_user_ids: Optional[Sequence[UUID]] = None,
    ) -> DashboardSummary:
        """Return the four headline counts and the funnel.

        ``visible_user_ids`` is the caller's role scope: ``None`` reads the whole
        tenant (admin), a list reads only the leads assigned to those users, so a
        manager sees their team's pipeline and a user sees their own.
        """
        scope_param = (
            None
            if visible_user_ids is None
            else [str(user_id) for user_id in visible_user_ids]
        )
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    stage_rows = await _load_stages(cur, tenant_id)
                    sale_stage_id = _sale_stage_id(stage_rows)
                    lost_stage_id = _stage_id_named(stage_rows, LOST_STAGE_NAME)

                    await cur.execute(
                        _METRICS_SQL,
                        (
                            window.previous_start,
                            window.start,
                            window.end,
                            sale_stage_id,
                            lost_stage_id,
                            LEAD_STATUS_OPEN,
                            lost_stage_id is not None,
                            scope_param,
                            tenant_id,
                        ),
                    )
                    metrics_row = await cur.fetchone()
                    await cur.execute(
                        _FUNNEL_SQL,
                        (
                            UNASSIGNED_BUCKET_KEY,
                            tenant_id,
                            LEAD_STATUS_OPEN,
                            scope_param,
                            scope_param,
                        ),
                    )
                    count_rows = await cur.fetchall()
        except Exception as exc:  # noqa: BLE001 - translated below
            logger.error(
                "Error loading dashboard tenant_id=%s: %s",
                tenant_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException("Loading dashboard metrics failed") from exc

        lost = _counts(metrics_row, "lost", "previous_lost")

        return DashboardSummary(
            window=window,
            metrics=DashboardMetrics(
                new_leads=_counts(metrics_row, "new_leads", "previous_new_leads"),
                # "Active" is current stock, so it has no previous window to be
                # compared against; its delta stays empty on the card.
                active=MetricCounts(
                    current=int(metrics_row["active"] or 0) if metrics_row else 0
                ),
                sales=_counts(metrics_row, "sales", "previous_sales"),
                lost=lost,
            ),
            funnel=_funnel_rows(
                stage_rows,
                count_rows,
                lost_stage_id=lost_stage_id,
                lost_count=lost.current,
            ),
        )


_analytic_service: Optional[AnalyticService] = None


def get_analytic_service() -> AnalyticService:
    global _analytic_service
    if _analytic_service is None:
        _analytic_service = AnalyticService()
    return _analytic_service


def default_window(now: Optional[datetime] = None) -> DateWindow:
    """Month to date, the window the dashboard opens on."""
    reference = now or datetime.now(timezone.utc)
    start = reference.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return DateWindow(start=start, end=reference)

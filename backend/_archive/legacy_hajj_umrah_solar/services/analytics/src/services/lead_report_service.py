"""The lead analytics report: one cohort, four dimensions, one read.

The Analytics screen is a report over a *cohort*: the leads captured inside the
selected window, followed to today. Counting the cards and all three tables over
that one set is what lets a row's ``active + closed`` equal its ``leads`` and
every table total the cards above it, so the report cannot contradict itself.

What each figure means:

* **Total Leads** — rows in ``contacts`` created inside the window.
* **Active** — those leads whose ``status`` is still ``open``; the ``closed``
  column is the rest, so the two always add up to ``leads``.
* **Sales** — leads sitting in the tenant's Sale stage whose ``sale_at`` fell
  inside the window. ``sale_at`` is stamped by the contacts service when a lead
  enters that stage (list edit or Kanban drag) and cleared when it leaves, so a
  lead that was moved back out is no longer counted.
* **Lost** — leads closed *without* sitting in the Sale stage.

Each dimension credits a lead exactly once:

* team — its assignee (``assigned_user_id``), labelled with the current user
  name and falling back to ``contacts.owner``;
* source — the source name stored on the lead (``lead_sources`` is the picker,
  not a foreign key);
* product — the product on its quote, with a lead that carries several lines
  collapsed into one "Custom" row;
* city — its city, with leads captured without one grouped as "Unknown".

The two distribution cards split the same open leads: the pipeline card drops
the Sale and Lost stages, and the ageing card buckets by the month of capture, so
both add up to the Active card. The monthly chart is the one flow view: each bar
dates sales and losses by the month the event happened.

The counts and the money come from the database; every ratio on the screen
(conversion, closed rate, averages) is derived in the browser, so a rounding
difference can never make two panels disagree.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence
from uuid import UUID

from backend.libs.common.exceptions import DatabaseException
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.analytics.src.domain.constants import (
    CONTACT_PRODUCT_TYPE_LABELS,
    LEAD_AGE_BUCKET_IDS,
    REPORT_KPI_ACTIVE,
    REPORT_KPI_LOST,
    REPORT_KPI_SALE,
    REPORT_KPI_SPECS,
    REPORT_KPI_TOTAL_LEADS,
    TREND_MAX_BUCKETS,
    UNASSIGNED_BUCKET_KEY,
    UNASSIGNED_BUCKET_NAME,
)
from backend.services.analytics.src.domain.models import (
    DateWindow,
    FilterOption,
    LeadAgeBucket,
    LeadBreakdownRow,
    LeadKpiValue,
    LeadReport,
    LeadReportHealth,
    LeadTrendPoint,
    MetricCounts,
    ReportFilters,
    StageDistributionRow,
)
from backend.services.analytics.src.repositories.lead_report_repository import (
    fetch_report_rows,
    fetch_report_user_options,
)
from backend.services.analytics.src.services.stage_catalog import (
    load_stages,
    lost_stage_id,
    sale_stage_id,
)

logger = get_logger(__name__)


def _count(row: Mapping[str, Any], key: str) -> int:
    """Read one count out of a result row, treating NULL as zero."""
    return int(row.get(key) or 0)


def _kpi_values(metrics: Mapping[str, Any]) -> tuple[LeadKpiValue, ...]:
    """The four headline cards, in render order.

    Only ``active`` is read without a baseline: it is the cohort's stock today,
    not something that happened inside the window, so it has no like-for-like
    predecessor and the card shows no delta.
    """
    counts = {
        REPORT_KPI_TOTAL_LEADS: MetricCounts(
            current=_count(metrics, "leads"),
            previous=_count(metrics, "previous_leads"),
        ),
        REPORT_KPI_ACTIVE: MetricCounts(current=_count(metrics, "active")),
        REPORT_KPI_SALE: MetricCounts(
            current=_count(metrics, "sale"),
            previous=_count(metrics, "previous_sale"),
        ),
        REPORT_KPI_LOST: MetricCounts(
            current=_count(metrics, "lost"),
            previous=_count(metrics, "previous_lost"),
        ),
    }
    return tuple(
        LeadKpiValue(
            id=spec.id,
            label=spec.label,
            hint=spec.hint,
            counts=counts[spec.id],
        )
        for spec in REPORT_KPI_SPECS
    )


def _health(metrics: Mapping[str, Any]) -> LeadReportHealth:
    """The money and the overdue count, the two facts that are not lead counts."""
    return LeadReportHealth(
        won_value=float(metrics.get("won_value") or 0.0),
        overdue_follow_ups=_count(metrics, "overdue_follow_ups"),
    )


def _breakdown_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    translate_sublabel: bool = False,
) -> tuple[LeadBreakdownRow, ...]:
    """Map one dimension's result rows onto the table's rows.

    The database already ordered them by lead count, so the table opens on the
    biggest contributor. Only the product dimension carries a sublabel, and it
    arrives as the stored ``product_type``; the catalogue group is what the
    table prints, so it is translated here. A value that is not a catalogue
    group of its own (the "Multiple products" note on the Custom row) is printed
    as it arrives.
    """
    result: list[LeadBreakdownRow] = []
    for row in rows:
        sublabel = row.get("dim_sublabel")
        if sublabel is not None and translate_sublabel:
            stored = str(sublabel)
            sublabel = CONTACT_PRODUCT_TYPE_LABELS.get(stored.lower(), stored)
        result.append(
            LeadBreakdownRow(
                key=str(row["dim_key"]),
                label=str(row.get("dim_label") or ""),
                leads=_count(row, "leads"),
                active=_count(row, "active"),
                closed=_count(row, "closed"),
                sale=_count(row, "sale"),
                sublabel=str(sublabel) if sublabel else None,
            )
        )
    return tuple(result)


def _stage_rows(
    stage_rows: Sequence[Mapping[str, Any]],
    count_rows: Sequence[Mapping[str, Any]],
    *,
    sale_stage_id: str | None,
    lost_stage_id: str | None,
) -> tuple[StageDistributionRow, ...]:
    """Lay the open leads out in pipeline order.

    The Sale and Lost stages are skipped on purpose: a lead parked in either has
    left the open pipeline, and counting it here would double it against the
    Active card. Leftover buckets are leads with no stage at all; they are sorted
    by key so two calls with the same data always return the same payload.
    """
    counts = {
        str(row["bucket_key"]): _count(row, "lead_count") for row in count_rows
    }

    rows: list[StageDistributionRow] = []
    for stage in stage_rows:
        key = str(stage["id"])
        if key in (sale_stage_id, lost_stage_id):
            # Drop the bucket as well: leaving it in ``counts`` would let it
            # come back below as an unknown leftover, keyed by a bare stage id.
            counts.pop(key, None)
            continue
        rows.append(
            StageDistributionRow(
                key=key,
                name=str(stage["name"]),
                count=counts.pop(key, 0),
            )
        )

    unassigned = counts.pop(UNASSIGNED_BUCKET_KEY, 0)
    if unassigned:
        rows.append(
            StageDistributionRow(
                key=UNASSIGNED_BUCKET_KEY,
                name=UNASSIGNED_BUCKET_NAME,
                count=unassigned,
            )
        )

    rows.extend(
        StageDistributionRow(key=key, name=key, count=counts[key])
        for key in sorted(counts)
    )
    return tuple(rows)


def _age_buckets(rows: Sequence[Mapping[str, Any]]) -> tuple[LeadAgeBucket, ...]:
    """The ageing buckets in their canonical order.

    Every bucket is returned once something is open, including the empty ones, so
    the card keeps its shape while the range changes. With nothing open the list
    is empty and the card shows its own empty state instead of four zero bars.
    """
    counts = {str(row["bucket"]): _count(row, "lead_count") for row in rows}
    if not any(counts.values()):
        return ()
    return tuple(
        LeadAgeBucket(id=bucket_id, count=counts.get(bucket_id, 0))
        for bucket_id in LEAD_AGE_BUCKET_IDS
    )


def _trend_points(rows: Sequence[Mapping[str, Any]]) -> tuple[LeadTrendPoint, ...]:
    """The monthly flow series, oldest month dropped first when it gets long."""
    points = [
        LeadTrendPoint(
            period_start=row["period_start"],
            leads=_count(row, "leads"),
            sales=_count(row, "sales"),
            lost=_count(row, "lost"),
        )
        for row in rows
    ]
    return tuple(points[-TREND_MAX_BUCKETS:])


class LeadReportService:
    """Tenant-scoped analytics report over the leads captured in a window."""

    async def get_lead_report(
        self,
        tenant_id: str,
        window: DateWindow,
        filters: ReportFilters | None = None,
        visible_user_ids: Sequence[UUID] | None = None,
    ) -> LeadReport:
        """Return every number the analytics screen renders, in one read.

        ``filters`` narrows the cohort *before* any count, so the cards, the
        charts and every table describe the same smaller set of leads.
        ``visible_user_ids`` is the caller's role scope: ``None`` for an admin,
        otherwise the assignees they may read, which narrows the cohort the same
        way and also limits the user picker's options.
        """
        resolved_filters = filters or ReportFilters()
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    stages = await load_stages(cur, tenant_id)
                    sold_stage = sale_stage_id(stages)
                    lost_stage = lost_stage_id(stages)
                    rows = await fetch_report_rows(
                        cur,
                        tenant_id,
                        window,
                        sale_stage_id=sold_stage,
                        lost_stage_id=lost_stage,
                        filters=resolved_filters,
                        visible_user_ids=visible_user_ids,
                    )
                    user_options = await fetch_report_user_options(
                        cur, tenant_id, visible_user_ids
                    )
        except Exception as exc:  # noqa: BLE001 - translated below
            logger.error(
                "Error loading the lead report tenant_id=%s: %s",
                tenant_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException("Loading the lead analytics report failed") from exc

        return LeadReport(
            window=window,
            kpis=_kpi_values(rows.metrics),
            health=_health(rows.metrics),
            trend=_trend_points(rows.trend),
            stages=_stage_rows(
                stages,
                rows.stages,
                sale_stage_id=sold_stage,
                lost_stage_id=lost_stage,
            ),
            aging=_age_buckets(rows.ageing),
            users=_breakdown_rows(rows.owners),
            sources=_breakdown_rows(rows.sources),
            products=_breakdown_rows(rows.products, translate_sublabel=True),
            cities=_breakdown_rows(rows.cities),
            user_options=tuple(
                FilterOption(value=str(row["value"]), label=str(row["label"]))
                for row in user_options
            ),
        )


_lead_report_service: LeadReportService | None = None


def get_lead_report_service() -> LeadReportService:
    global _lead_report_service
    if _lead_report_service is None:
        _lead_report_service = LeadReportService()
    return _lead_report_service

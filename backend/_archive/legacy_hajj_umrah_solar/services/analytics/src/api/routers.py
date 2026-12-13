"""HTTP routes for the tenant analytics.

Public surface (mounted through the gateway as ``/api/v1``)::

    GET "/dashboard/summary"  the four headline lead counts plus the pipeline funnel
    GET "/analytics/leads"    the lead report: cards, charts and breakdown tables

Both screens read the same tables and resolve the Sale stage the same way, so
they cannot tell different stories about the same lead.

The handlers stay thin: resolve the date range from the query string, call the
service, map the domain objects onto the response schemas. No SQL, and no
``HTTPException`` for domain cases — typed exceptions bubble to the handler
registered in ``main.py``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from backend.libs.auth.permissions import (
    get_current_user,
    get_lead_visibility_scope,
    require_lead_collaborator,
)
from backend.libs.common.exceptions import ValidationException
from backend.services.analytics.src.api.schemas import (
    AnalyticsFilterOptionResponse,
    AnalyticsHealthResponse,
    AnalyticsReportResponse,
    AnalyticsWindowResponse,
    DashboardKpiResponse,
    DashboardSummaryResponse,
    FunnelBucketResponse,
    LeadAgeBucketResponse,
    LeadBreakdownRowResponse,
    LeadReportKpiResponse,
    LeadTrendPointResponse,
    StageDistributionResponse,
)
from backend.services.analytics.src.domain.constants import (
    KPI_SPECS,
    REPORT_PRODUCT_TYPE_FILTERS,
)
from backend.services.analytics.src.domain.models import (
    DashboardSummary,
    DateWindow,
    LeadBreakdownRow,
    LeadReport,
    ReportFilters,
    window_from_bounds,
)
from backend.services.analytics.src.services.analytic_service import (
    default_window,
    get_analytic_service,
)
from backend.services.analytics.src.services.lead_report_service import (
    get_lead_report_service,
)

# Reading the dashboard is part of working a lead, so it shares the Contacts
# gate: every tenant role that can see a lead can see how the pipeline is doing.
_DASHBOARD_ACCESS = require_lead_collaborator()

# The analytics report is the same data read longer, so it keeps the same gate.
_REPORT_ACCESS = require_lead_collaborator()

dashboard_router = APIRouter(
    prefix="/api/v1/dashboard",
    tags=["Dashboard"],
    redirect_slashes=False,
)

analytics_router = APIRouter(
    prefix="/api/v1/analytics",
    tags=["Analytics"],
    redirect_slashes=False,
)


def _as_utc(value: datetime) -> datetime:
    """Treat a timestamp without an offset as UTC.

    The column is ``timestamptz``, so a naive bound would otherwise be read in
    the server session's zone and silently shift the whole range.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _resolve_window(
    start_at: Optional[datetime],
    end_at: Optional[datetime],
) -> DateWindow:
    """Resolve the selected range, defaulting to the current month so far."""
    if start_at is None and end_at is None:
        return default_window()
    if start_at is None or end_at is None:
        raise ValidationException(
            "Provide both `from` and `to`, or omit both for the current month",
            field="from" if start_at is None else "to",
        )
    return window_from_bounds(_as_utc(start_at), _as_utc(end_at))


def _resolve_filters(
    user_ids: Optional[list[UUID]],
    product_types: Optional[list[str]],
) -> ReportFilters:
    """Normalise the two narrowing lists the screen sends.

    Product groups are matched against the stored ``product_type`` values, so an
    unknown one is a client bug: rejecting it beats returning a report that is
    silently empty. Order is kept and duplicates are dropped, so the same
    selection always produces the same payload.
    """
    cleaned_types: list[str] = []
    for value in product_types or ():
        text = str(value).strip().lower()
        if not text:
            continue
        if text not in REPORT_PRODUCT_TYPE_FILTERS:
            raise ValidationException(
                f"Unknown product type `{text}`",
                field="product_type",
            )
        if text not in cleaned_types:
            cleaned_types.append(text)

    cleaned_users = list(dict.fromkeys(str(value) for value in (user_ids or ())))
    return ReportFilters(
        user_ids=tuple(cleaned_users),
        product_types=tuple(cleaned_types),
    )


def _to_response(tenant_id: str, summary: DashboardSummary) -> DashboardSummaryResponse:
    """Map the aggregate onto the payload the dashboard screen renders."""
    metrics = summary.metrics.by_kpi_id()
    # Each row is measured against its own base, which the row declares; the
    # payload carries that base so the screen does not have to re-derive it.
    open_total = summary.open_total
    created_total = summary.created_total

    return DashboardSummaryResponse(
        tenant_id=tenant_id,
        start_at=summary.window.start,
        end_at=summary.window.end,
        kpis=[
            DashboardKpiResponse(
                id=spec.id,
                label=spec.label,
                value=metrics[spec.id].current,
                delta=metrics[spec.id].delta,
                hint=spec.hint,
            )
            for spec in KPI_SPECS
        ],
        buckets=[
            FunnelBucketResponse(
                key=row.key,
                name=row.name,
                count=row.count,
                percent=row.share_of(open_total, created_total),
                percent_of=row.percent_of,
            )
            for row in summary.funnel
        ],
    )


def _breakdown_responses(
    rows: tuple[LeadBreakdownRow, ...],
) -> list[LeadBreakdownRowResponse]:
    """Map one dimension's domain rows onto the table's rows."""
    return [
        LeadBreakdownRowResponse(
            key=row.key,
            label=row.label,
            sublabel=row.sublabel,
            leads=row.leads,
            active=row.active,
            closed=row.closed,
            sale=row.sale,
        )
        for row in rows
    ]


def _to_report_response(report: LeadReport) -> AnalyticsReportResponse:
    """Map the cohort aggregate onto the payload the analytics screen renders."""
    return AnalyticsReportResponse(
        window=AnalyticsWindowResponse(
            from_=report.window.start,
            to=report.window.end,
        ),
        kpis=[
            LeadReportKpiResponse(
                id=kpi.id,
                label=kpi.label,
                value=kpi.value,
                delta=kpi.delta,
                hint=kpi.hint,
            )
            for kpi in report.kpis
        ],
        health=AnalyticsHealthResponse(
            won_value=report.health.won_value,
            overdue_follow_ups=report.health.overdue_follow_ups,
        ),
        trend=[
            LeadTrendPointResponse(
                period_start=point.period_start,
                leads=point.leads,
                sales=point.sales,
                lost=point.lost,
            )
            for point in report.trend
        ],
        stages=[
            StageDistributionResponse(
                key=stage.key,
                name=stage.name,
                count=stage.count,
            )
            for stage in report.stages
        ],
        aging=[
            LeadAgeBucketResponse(id=bucket.id, count=bucket.count)
            for bucket in report.aging
        ],
        users=_breakdown_responses(report.users),
        sources=_breakdown_responses(report.sources),
        products=_breakdown_responses(report.products),
        cities=_breakdown_responses(report.cities),
        user_options=[
            AnalyticsFilterOptionResponse(value=option.value, label=option.label)
            for option in report.user_options
        ],
    )


@dashboard_router.get(
    "/summary",
    response_model=DashboardSummaryResponse,
    summary="Dashboard summary",
    description=(
        "Returns the four headline lead counts (new, active, sale, lost) and the "
        "pipeline funnel. Sale and Lost are read from the stage a lead sits in "
        "(the `Sale` and `Lost` stages of `lead_pipeline_stages`), dated by the "
        "moment it reached that stage. Omit both bounds to read the current month "
        "to date; every range is compared against the equally long window "
        "immediately before it."
    ),
)
async def get_dashboard_summary(
    start_at: Optional[datetime] = Query(
        None,
        alias="from",
        description="Inclusive ISO-8601 start of the range",
    ),
    end_at: Optional[datetime] = Query(
        None,
        alias="to",
        description="Inclusive ISO-8601 end of the range",
    ),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_DASHBOARD_ACCESS),
    visible_user_ids: Optional[tuple[UUID, ...]] = Depends(get_lead_visibility_scope),
) -> DashboardSummaryResponse:
    """Return every number the dashboard renders, in one read."""
    window = _resolve_window(start_at, end_at)
    summary = await get_analytic_service().get_dashboard_summary(
        current_user["tenant_id"],
        window,
        visible_user_ids,
    )
    return _to_response(current_user["tenant_id"], summary)


@analytics_router.get(
    "/leads",
    response_model=AnalyticsReportResponse,
    summary="Lead analytics report",
    description=(
        "Returns every figure the analytics screen renders in one read: the four "
        "headline cards, won value and overdue follow-ups, the monthly lead flow, "
        "open leads per stage and per age bucket, and the team, source, product "
        "and city breakdowns. All of it follows the leads captured in the "
        "selected range, followed to today, so the tables total the cards. A lead "
        "counts as a sale when it sits in the tenant's Sale stage and its "
        "`sale_at` falls inside the range; active and closed come from the lead's "
        "`status`. Omit both bounds to read the current month to date; every "
        "delta is measured against the equally long window before it. "
        "Repeat `user_ids` to keep only the leads assigned to those users, and "
        "repeat `product_types` to keep only the leads quoting at least one line "
        "of those catalogue groups; both narrow the whole report before anything "
        "is counted. `user_options` echoes every user the filter can select."
    ),
)
async def get_lead_analytics_report(
    start_at: Optional[datetime] = Query(
        None,
        alias="from",
        description="Inclusive ISO-8601 start of the range",
    ),
    end_at: Optional[datetime] = Query(
        None,
        alias="to",
        description="Inclusive ISO-8601 end of the range",
    ),
    user_ids: Optional[list[UUID]] = Query(
        None,
        description="Only leads assigned to these users; omit for every user",
    ),
    product_types: Optional[list[str]] = Query(
        None,
        description=(
            "Only leads quoting at least one line in these catalogue groups "
            "(panels, inverters, batteries, services, packages, ecommerce, "
            "custom); omit for every group"
        ),
    ),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_REPORT_ACCESS),
    visible_user_ids: Optional[tuple[UUID, ...]] = Depends(get_lead_visibility_scope),
) -> AnalyticsReportResponse:
    """Return every number the analytics screen renders, in one read."""
    window = _resolve_window(start_at, end_at)
    filters = _resolve_filters(user_ids, product_types)
    report = await get_lead_report_service().get_lead_report(
        current_user["tenant_id"],
        window,
        filters,
        visible_user_ids,
    )
    return _to_report_response(report)


router = APIRouter(redirect_slashes=False)
router.include_router(dashboard_router)
router.include_router(analytics_router)

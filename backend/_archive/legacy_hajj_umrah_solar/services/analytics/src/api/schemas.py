"""Pydantic I/O models for the analytics service.

Only responses: both screens are reads, so there is no request body to validate —
the date range arrives as two query parameters.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class DashboardKpiResponse(BaseModel):
    """One headline card."""

    id: str = Field(
        ...,
        description="Card identity: new-leads, active, sale or closed",
    )
    label: str = Field(..., description="Card title")
    value: int = Field(..., ge=0, description="The number the card displays")
    delta: Optional[float] = Field(
        None,
        description=(
            "Percent change against the equally long window before the selected "
            "one; null when that window holds no baseline"
        ),
    )
    hint: Optional[str] = Field(None, description="One line explaining the metric")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "new-leads",
                "label": "New Leads",
                "value": 42,
                "delta": 12.5,
                "hint": "Leads created in the selected range",
            }
        }
    )


class FunnelBucketResponse(BaseModel):
    """One row of the funnel: a pipeline stage, or the Lost row that closes it.

    ``key`` is a pipeline stage id, or ``open`` for leads that carry no stage —
    the same fallback the Contacts board uses, so the funnel and the board can
    never tell different stories.

    ``percent_of`` says what ``percent`` is a share of, because the row is not
    always comparable to its neighbours: stage rows split the open leads between
    them, while the Lost row reports the leads lost in the range as a share of
    the leads *created* in it.
    """

    key: str = Field(..., description="Pipeline stage id, or `open` when unassigned")
    name: str = Field(..., description="Stage name to display")
    count: int = Field(
        ...,
        ge=0,
        description=(
            "Open leads sitting in this stage, or for the Lost row the leads "
            "lost in the selected range"
        ),
    )
    percent: float = Field(
        ...,
        ge=0,
        le=100,
        description="Share of `percent_of`'s base, 0..100",
    )
    percent_of: str = Field(
        ...,
        description=(
            "Base of `percent`: open_leads for stage rows, created_leads for the "
            "Lost row"
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "key": "6d5c4b3a-2f1e-4d3c-8b7a-9f0e1d2c3b4a",
                "name": "Site Survey",
                "count": 12,
                "percent": 28.6,
                "percent_of": "open_leads",
            }
        }
    )


class DashboardSummaryResponse(BaseModel):
    """The whole dashboard screen in one payload."""

    tenant_id: str = Field(..., description="Tenant UUID")
    start_at: datetime = Field(..., description="Inclusive start of the selected range")
    end_at: datetime = Field(..., description="Inclusive end of the selected range")
    kpis: list[DashboardKpiResponse] = Field(
        ...,
        description="The four headline cards, in render order",
    )
    buckets: list[FunnelBucketResponse] = Field(
        ...,
        description=(
            "One entry per pipeline stage, in pipeline order, plus the Lost row"
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "tenant_id": "tnt_9f0e1d2c",
                "start_at": "2026-11-01T00:00:00Z",
                "end_at": "2026-11-08T23:59:59Z",
                "kpis": [
                    {
                        "id": "new-leads",
                        "label": "New Leads",
                        "value": 42,
                        "delta": 12.5,
                        "hint": "Leads created in the selected range",
                    }
                ],
                "buckets": [
                    {
                        "key": "6d5c4b3a-2f1e-4d3c-8b7a-9f0e1d2c3b4a",
                        "name": "Site Survey",
                        "count": 12,
                        "percent": 28.6,
                        "percent_of": "open_leads",
                    }
                ],
            }
        }
    )


class AnalyticsWindowResponse(BaseModel):
    """The window the report describes, echoed so the browser can label it."""

    model_config = ConfigDict(populate_by_name=True)

    from_: datetime = Field(
        ...,
        alias="from",
        description="Inclusive ISO-8601 start of the selected window",
    )
    to: datetime = Field(
        ...,
        description="Inclusive ISO-8601 end of the selected window",
    )


class LeadReportKpiResponse(BaseModel):
    """One headline card of the analytics report."""

    id: str = Field(
        ...,
        description="Card identity: total-leads, active, sale or lost",
    )
    label: str = Field(..., description="Card title")
    value: int = Field(..., ge=0, description="The number the card displays")
    delta: Optional[float] = Field(
        None,
        description=(
            "Percent change against the equally long window before the selected "
            "one; null when that window holds no baseline, and always null for "
            "Active, which is a snapshot of today"
        ),
    )
    hint: Optional[str] = Field(None, description="One line explaining the metric")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "sale",
                "label": "Sales",
                "value": 18,
                "delta": 12.5,
                "hint": "Sale stage reached inside the selected period",
            }
        }
    )


class LeadBreakdownRowResponse(BaseModel):
    """One row of a breakdown table: a team member, a source, a product or a city.

    ``active`` is the part of ``leads`` still open and ``closed`` the rest, so the
    two add up to ``leads``. ``sale`` counts the leads sold inside the window; the
    lost leads a row contributed are ``closed - sale``. Every ratio the table
    shows is derived in the browser from these counts.
    """

    key: str = Field(..., description="Stable row identity within the table")
    label: str = Field(..., description="Primary text the table prints")
    sublabel: Optional[str] = Field(
        None,
        description="Secondary line under the label, e.g. a product's catalogue group",
    )
    leads: int = Field(..., ge=0, description="Leads this row captured in the window")
    active: int = Field(..., ge=0, description="Of those, still open today")
    closed: int = Field(..., ge=0, description="Of those, no longer open")
    sale: int = Field(..., ge=0, description="Of those, sold inside the window")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "key": "product:6d5c4b3a-2f1e-4d3c-8b7a-9f0e1d2c3b4a",
                "label": "Tiger Neo 580 W",
                "sublabel": "Panels",
                "leads": 42,
                "active": 15,
                "closed": 27,
                "sale": 11,
            }
        }
    )


class LeadTrendPointResponse(BaseModel):
    """One month of the lead flow chart."""

    period_start: datetime = Field(
        ...,
        description=(
            "First day of the bucket, without an offset so the browser labels "
            "the month in the viewer's own zone"
        ),
    )
    leads: int = Field(..., ge=0, description="Leads captured in that month")
    sales: int = Field(..., ge=0, description="Leads sold in that month")
    lost: int = Field(..., ge=0, description="Leads lost in that month")


class StageDistributionResponse(BaseModel):
    """Open leads sitting in one pipeline stage."""

    key: str = Field(..., description="Pipeline stage id, or `open` when unassigned")
    name: str = Field(..., description="Stage name to display")
    count: int = Field(..., ge=0, description="Open leads in this stage")


class LeadAgeBucketResponse(BaseModel):
    """How many open leads have been waiting for this long."""

    id: str = Field(..., description="Bucket identity: 0-7d, 8-14d, 15-30d or 31d+")
    count: int = Field(..., ge=0, description="Open leads in this bucket")


class AnalyticsHealthResponse(BaseModel):
    """The two facts that are neither a lead count nor a ratio of two of them."""

    won_value: float = Field(
        ...,
        ge=0,
        description="Final price of the leads sold in the window, tenant currency",
    )
    overdue_follow_ups: int = Field(
        ...,
        ge=0,
        description="Open leads whose follow-up date has already passed",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"won_value": 503200.0, "overdue_follow_ups": 19}
        }
    )


class AnalyticsFilterOptionResponse(BaseModel):
    """One selectable user in the report's filter bar.

    Sent with the report rather than fetched separately so the picker lists
    exactly the ids the endpoint filters on, and so a mocked report and a live
    one present the same choices.
    """

    value: str = Field(..., description="User UUID, as accepted by `?user_ids=`")
    label: str = Field(..., description="Name, falling back to the e-mail")


class AnalyticsReportResponse(BaseModel):
    """The whole analytics screen in one payload.

    One read for every panel, so the cards, the charts and the tables describe
    the same cohort of leads and cannot contradict each other.
    """

    window: AnalyticsWindowResponse = Field(
        ...,
        description="The window the report describes",
    )
    kpis: list[LeadReportKpiResponse] = Field(
        ...,
        description="The four headline cards, in render order",
    )
    health: AnalyticsHealthResponse = Field(
        ...,
        description="Won value and overdue follow-ups",
    )
    trend: list[LeadTrendPointResponse] = Field(
        ...,
        description="Lead flow per month, oldest first",
    )
    stages: list[StageDistributionResponse] = Field(
        ...,
        description=(
            "Open leads per pipeline stage, in pipeline order, without the Sale "
            "and Lost stages"
        ),
    )
    aging: list[LeadAgeBucketResponse] = Field(
        ...,
        description="Open leads per age bucket, oldest bucket last",
    )
    users: list[LeadBreakdownRowResponse] = Field(
        ...,
        description="Team performance, busiest first",
    )
    sources: list[LeadBreakdownRowResponse] = Field(
        ...,
        description="Source performance, busiest first",
    )
    products: list[LeadBreakdownRowResponse] = Field(
        ...,
        description=(
            "Product performance, busiest first; a lead with several product "
            "lines is counted once under Custom"
        ),
    )
    cities: list[LeadBreakdownRowResponse] = Field(
        ...,
        description="City performance, busiest first",
    )
    user_options: list[AnalyticsFilterOptionResponse] = Field(
        ...,
        description=(
            "Every user of the tenant, as filter-bar options; read without the "
            "current filters so narrowing never hides the other choices"
        ),
    )

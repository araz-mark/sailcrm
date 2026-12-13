"""Value objects for the dashboard aggregate and the lead report.

The services return these; the routers map them onto the response schemas. They
carry the *definitions* that make the numbers agree — the window that is
compared, the fact that every metric has a previous-period counterpart, and the
fact that a funnel row's percentage has a declared base — so none of that is
re-decided in the HTTP layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from backend.libs.common.exceptions import ValidationException
from backend.services.analytics.src.domain.constants import (
    KPI_ACTIVE,
    KPI_LOST,
    KPI_NEW_LEADS,
    KPI_SALE,
    PERCENT_OF_CREATED_LEADS,
    PERCENT_OF_OPEN_LEADS,
)


@dataclass(frozen=True)
class DateWindow:
    """The selected range plus the equally long window immediately before it."""

    start: datetime
    end: datetime

    @property
    def previous_start(self) -> datetime:
        """First instant of the comparison window.

        The comparison window is as long as the selected one and ends where it
        starts, so "this month" is compared against the whole previous month
        even when today is the 8th.
        """
        return self.start - (self.end - self.start)


@dataclass(frozen=True)
class MetricCounts:
    """A metric inside the selected window, and the same metric before it."""

    current: int = 0
    previous: int = 0

    @property
    def delta(self) -> Optional[float]:
        """Percent change against the previous window, or ``None`` when unknown.

        A window that counted nothing gives no baseline to divide by, so the
        card is left without a delta rather than being told it grew by 100% (or
        by infinity) from zero.
        """
        if self.previous <= 0:
            return None
        return round((self.current - self.previous) / self.previous * 100, 1)


@dataclass(frozen=True)
class DashboardMetrics:
    """The four headline numbers."""

    new_leads: MetricCounts = MetricCounts()
    active: MetricCounts = MetricCounts()
    sales: MetricCounts = MetricCounts()
    lost: MetricCounts = MetricCounts()

    def by_kpi_id(self) -> dict[str, MetricCounts]:
        """Index the metrics by the card id they belong to."""
        return {
            KPI_NEW_LEADS: self.new_leads,
            KPI_ACTIVE: self.active,
            KPI_SALE: self.sales,
            KPI_LOST: self.lost,
        }


@dataclass(frozen=True)
class FunnelRow:
    """One pipeline stage in the funnel, or the Lost row that closes it.

    Stage rows hold the leads still open in that stage; the Lost row is the odd
    one out because a lost lead has already left the open funnel, so it reports
    the leads lost in the range instead and is measured against the leads
    created in it (``percent_of``).
    """

    key: str
    name: str
    count: int
    percent_of: str = PERCENT_OF_OPEN_LEADS

    @property
    def is_open_row(self) -> bool:
        """Whether this row counts toward the open-lead total."""
        return self.percent_of == PERCENT_OF_OPEN_LEADS

    def share_of(self, open_total: int, created_total: int) -> float:
        """This row's share of its own base, as a 0..100 percentage.

        Stage rows are a share of every open lead so the column reads as a
        pipeline split; the Lost row is a share of the leads created in the
        range, which is the number a team actually acts on ("we lost 12% of this
        month's leads").
        """
        base = created_total if self.percent_of == PERCENT_OF_CREATED_LEADS else open_total
        if base <= 0:
            return 0.0
        return round(self.count / base * 100, 1)


@dataclass(frozen=True)
class DashboardSummary:
    """Everything the dashboard screen renders, from one read."""

    window: DateWindow
    metrics: DashboardMetrics
    funnel: tuple[FunnelRow, ...]

    @property
    def open_total(self) -> int:
        """Every open lead, i.e. the denominator the stage shares use.

        The Lost row is excluded: it counts leads that are no longer open, and
        adding it here would make every other stage's percentage too small.
        """
        return sum(row.count for row in self.funnel if row.is_open_row)

    @property
    def created_total(self) -> int:
        """Leads created in the range, i.e. the denominator the Lost row uses."""
        return self.metrics.new_leads.current


def window_from_bounds(start: datetime, end: datetime) -> DateWindow:
    """Build the window, rejecting a range that runs backwards."""
    if start > end:
        raise ValidationException("`from` must be on or before `to`", field="from")
    return DateWindow(start=start, end=end)


# ---------------------------------------------------------------------------
# Lead analytics report
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LeadKpiValue:
    """One headline card of the report, with its previous-cohort counterpart."""

    id: str
    label: str
    hint: str
    counts: MetricCounts = MetricCounts()

    @property
    def value(self) -> int:
        """The number the card displays."""
        return self.counts.current

    @property
    def delta(self) -> Optional[float]:
        """Percent change against the previous cohort, or ``None`` when unknown."""
        return self.counts.delta


@dataclass(frozen=True)
class LeadBreakdownRow:
    """One row of a breakdown table: a team member, a source, a product or a city.

    ``active`` is the part of ``leads`` still open today and ``closed`` is the
    rest, so ``active + closed == leads`` holds for every row. ``sale`` is the
    leads whose Sale-stage stamp fell inside the selected window; the lost leads
    a row contributed are ``closed - sale``.
    """

    key: str
    label: str
    leads: int = 0
    active: int = 0
    closed: int = 0
    sale: int = 0
    # Secondary line under the label, e.g. a product's catalogue group.
    sublabel: Optional[str] = None


@dataclass(frozen=True)
class LeadTrendPoint:
    """One month of the lead flow chart.

    ``period_start`` is the first day of the month as a *naive* timestamp: the
    browser formats the month label in the viewer's own zone, so an offset here
    would shift every bucket by a day.
    """

    period_start: datetime
    leads: int = 0
    sales: int = 0
    lost: int = 0


@dataclass(frozen=True)
class StageDistributionRow:
    """Open leads sitting in one pipeline stage.

    The Sale and Lost stages never appear: a lead parked in either has left the
    open pipeline, and counting it here would double it against the Active card.
    """

    key: str
    name: str
    count: int = 0


@dataclass(frozen=True)
class LeadAgeBucket:
    """How many open leads have been waiting for this long."""

    id: str
    count: int = 0


@dataclass(frozen=True)
class LeadReportHealth:
    """The two facts that are neither a lead count nor a ratio of two of them."""

    # Final price of the leads sold inside the window, in the tenant's currency.
    won_value: float = 0.0
    # Open leads whose follow-up date has already passed.
    overdue_follow_ups: int = 0


@dataclass(frozen=True)
class ReportFilters:
    """The narrowing applied before anything is counted.

    ``user_ids`` matches the lead's assignee (``contacts.assigned_user_id``), so
    it filters on a user id and never on the denormalised ``owner`` name — that
    column is a label, not an identity. ``product_types`` keeps the leads that
    quote at least one line of a selected catalogue group, so a lead quoting
    several groups is still counted once.

    Empty tuples mean "no filter": the report describes every lead in the
    window, which is what the screen shows until the user picks something.
    """

    user_ids: tuple[str, ...] = ()
    product_types: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        """Whether the report is unfiltered."""
        return not self.user_ids and not self.product_types


@dataclass(frozen=True)
class FilterOption:
    """One selectable value in the report's filter bar."""

    value: str
    label: str


@dataclass(frozen=True)
class LeadReport:
    """Everything the analytics screen renders, from one cohort scan."""

    window: DateWindow
    kpis: tuple[LeadKpiValue, ...]
    health: LeadReportHealth
    trend: tuple[LeadTrendPoint, ...]
    stages: tuple[StageDistributionRow, ...]
    aging: tuple[LeadAgeBucket, ...]
    users: tuple[LeadBreakdownRow, ...]
    sources: tuple[LeadBreakdownRow, ...]
    products: tuple[LeadBreakdownRow, ...]
    cities: tuple[LeadBreakdownRow, ...]
    # Every user the tenant can filter the report to. Read unfiltered on
    # purpose: narrowing the report must not remove the other choices from
    # the picker that produced the narrowing.
    user_options: tuple[FilterOption, ...] = ()

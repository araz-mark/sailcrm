"""Constants for the tenant dashboard and the lead analytics report.

The card ids are also the frontend's ``DashboardKpiId`` / ``LeadKpiId`` unions,
so they cross the wire verbatim; the labels and hints live here rather than in
the browser because the backend is the only side that knows what each number
counts.
"""

from __future__ import annotations

from dataclasses import dataclass

# ``contacts.status`` values (the table CHECKs this pair).
LEAD_STATUS_OPEN = "open"

# Stage names that decide the Sale and Lost figures. Stages are tenant-defined
# rows of ``lead_pipeline_stages``; these names are matched case-insensitively
# against ``contacts.stage_id``'s target, so a tenant that renames a stage loses
# the figure rather than silently counting the wrong one.
SALE_STAGE_NAME = "sale"
LOST_STAGE_NAME = "lost"

# What a funnel row's percentage is a share of: the open leads in the funnel, or
# the leads created in the range. Only the Lost row uses the latter.
PERCENT_OF_OPEN_LEADS = "open_leads"
PERCENT_OF_CREATED_LEADS = "created_leads"

# Bucket key for open leads that carry no stage: captured before the tenant drew
# its pipeline, or their stage was deleted (``contacts.stage_id`` is SET NULL).
UNASSIGNED_BUCKET_KEY = "open"
UNASSIGNED_BUCKET_NAME = "Unassigned"

KPI_NEW_LEADS = "new-leads"
KPI_ACTIVE = "active"
KPI_SALE = "sale"
# The frontend renders this card as "Lost"; its id stays ``closed`` because that
# is the union member the icon map and the card order are keyed by.
KPI_LOST = "closed"


@dataclass(frozen=True)
class KpiSpec:
    """One headline card: identity, copy, and the metric it reads."""

    id: str
    label: str
    hint: str


# Rendered in this order, left to right.
KPI_SPECS: tuple[KpiSpec, ...] = (
    KpiSpec(
        id=KPI_NEW_LEADS,
        label="New Leads",
        hint="Leads created in the selected range",
    ),
    KpiSpec(
        id=KPI_ACTIVE,
        label="Active Leads",
        hint="Open right now, whatever the range",
    ),
    KpiSpec(
        id=KPI_SALE,
        label="Sale",
        hint="Reached the Sale stage in the selected range",
    ),
    KpiSpec(
        id=KPI_LOST,
        label="Lost",
        hint="Reached the Lost stage in the selected range",
    ),
)


# ---------------------------------------------------------------------------
# Lead analytics report (``GET /api/v1/analytics/leads``)
# ---------------------------------------------------------------------------
# The report is a cohort: the leads *captured* in the selected window, followed
# to today. That is what lets a table row's ``active + closed`` equal its
# ``leads`` and every dimension total the same cohort the cards count.

REPORT_KPI_TOTAL_LEADS = "total-leads"
REPORT_KPI_ACTIVE = "active"
REPORT_KPI_SALE = "sale"
REPORT_KPI_LOST = "lost"


@dataclass(frozen=True)
class ReportKpiSpec:
    """One headline card of the analytics report."""

    id: str
    label: str
    hint: str


# Rendered in this order, left to right.
REPORT_KPI_SPECS: tuple[ReportKpiSpec, ...] = (
    ReportKpiSpec(
        id=REPORT_KPI_TOTAL_LEADS,
        label="Total Leads",
        hint="Captured in the selected period",
    ),
    ReportKpiSpec(
        id=REPORT_KPI_ACTIVE,
        label="Active Leads",
        hint="Still open today",
    ),
    ReportKpiSpec(
        id=REPORT_KPI_SALE,
        label="Sales",
        hint="Sale stage reached inside the selected period",
    ),
    ReportKpiSpec(
        id=REPORT_KPI_LOST,
        label="Lost Leads",
        hint="Closed without reaching the Sale stage",
    ),
)

# How long an open lead has been waiting, measured from ``created_at``. The ids
# are the frontend's ``LeadAgeBucketId`` union and are also the ORDER the card
# renders its rows in; the labels live in the browser.
AGE_BUCKET_0_7 = "0-7d"
AGE_BUCKET_8_14 = "8-14d"
AGE_BUCKET_15_30 = "15-30d"
AGE_BUCKET_31_PLUS = "31d+"
LEAD_AGE_BUCKET_IDS: tuple[str, ...] = (
    AGE_BUCKET_0_7,
    AGE_BUCKET_8_14,
    AGE_BUCKET_15_30,
    AGE_BUCKET_31_PLUS,
)

# Product attribution. A lead is credited to the product on its quote; a lead
# that asked for several things at once is not split across them, because the
# table has to total the cohort exactly once per lead. The row keys only need to
# be stable and unique inside the payload.
PRODUCT_ROW_PREFIX = "product:"
CUSTOM_PRODUCT_ROW_PREFIX = "product:custom:"
NO_PRODUCT_ROW_KEY = "product:none"
NO_PRODUCT_ROW_LABEL = "No products"
MULTI_PRODUCT_ROW_KEY = "product:multiple"
MULTI_PRODUCT_ROW_LABEL = "Custom"
MULTI_PRODUCT_ROW_SUBLABEL = "Multiple products"

# ``contact_products.product_type`` is stored lowercase (the CHECK in
# ``a7b8c9d0e1f2``); the table prints the catalogue group beside the name.
CONTACT_PRODUCT_TYPE_LABELS: dict[str, str] = {
    "panels": "Panels",
    "inverters": "Inverters",
    "batteries": "Batteries",
    "services": "Services",
    "packages": "Packages",
    "ecommerce": "Ecommerce",
    "custom": "Custom",
}

# The product groups the report can be narrowed to. Anything else is rejected
# as a 400 rather than silently matching no lead, because a typo in a filter is
# a client bug and an empty report would hide it.
REPORT_PRODUCT_TYPE_FILTERS: frozenset[str] = frozenset(CONTACT_PRODUCT_TYPE_LABELS)

# ``contacts.city`` is free text and nullable, so leads captured without one
# still get a row instead of vanishing from the table total. ``source`` is NOT
# NULL but may be blank, and a lead can carry neither an assignee nor an owner
# name; both get the same treatment so no dimension can drop a lead.
UNKNOWN_CITY_LABEL = "Unknown"
UNKNOWN_SOURCE_LABEL = "Unknown"
UNASSIGNED_OWNER_LABEL = "Unassigned"

# A chart longer than this stops being readable; older months are dropped rather
# than squeezed. Matches the browser mock's own cap.
TREND_MAX_BUCKETS = 12

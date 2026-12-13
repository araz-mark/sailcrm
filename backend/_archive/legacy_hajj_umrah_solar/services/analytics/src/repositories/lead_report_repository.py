"""SQL for the lead analytics report.

Kept apart from the service that shapes the rows, because every statement here
is an aggregate over ``contacts`` and cannot be expressed more clearly in an
ORM: one cohort scan is grouped by four dimensions and split by three
predicates, and the point of the report is that all of those describe the same
set of leads.

Two rules make the numbers agree and are applied identically everywhere:

* **One cohort.** A lead belongs to the report when it was created inside the
  selected window; the previous, equally long window is scanned in the same pass
  so a card's delta compares like with like.
* **One classification.** ``is_open`` is ``contacts.status`` (the lifecycle flag
  the lead list writes), a lead counted as *sold* sits in the tenant's Sale stage
  and carries a ``sale_at`` inside the window, and a *lost* lead is closed and
  outside that stage. Resolving the stage is the caller's job, so the write path
  in the contacts service and this read model cannot disagree about which stage
  means "sold".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence
from uuid import UUID

from psycopg import AsyncCursor

from backend.services.analytics.src.domain.constants import (
    AGE_BUCKET_0_7,
    AGE_BUCKET_8_14,
    AGE_BUCKET_15_30,
    AGE_BUCKET_31_PLUS,
    CUSTOM_PRODUCT_ROW_PREFIX,
    LEAD_STATUS_OPEN,
    MULTI_PRODUCT_ROW_KEY,
    MULTI_PRODUCT_ROW_LABEL,
    MULTI_PRODUCT_ROW_SUBLABEL,
    NO_PRODUCT_ROW_KEY,
    NO_PRODUCT_ROW_LABEL,
    PRODUCT_ROW_PREFIX,
    UNASSIGNED_BUCKET_KEY,
    UNASSIGNED_OWNER_LABEL,
    UNKNOWN_CITY_LABEL,
    UNKNOWN_SOURCE_LABEL,
)
from backend.services.analytics.src.domain.models import DateWindow, ReportFilters

_CONTACTS_TABLE = "contacts"
_LINES_TABLE = "contact_products"
_USERS_TABLE = "users"

# Shared prologue. ``scoped`` holds every lead of the current and the previous
# cohort with the flags the statements below filter on, so all of them describe
# one instant and one classification. The two filter columns narrow it before a
# single count happens, which is what keeps the cards and the tables describing
# the same, smaller cohort once the screen is filtered.
# Parameters, in order: previous_start, current_start, current_end,
# sale_stage_id, lost_stage_id, open_status, user_ids, product_types,
# scope_user_ids, tenant_id.
_COHORT_CTE = f"""
    WITH params AS (
        SELECT
            %s::timestamptz AS previous_start,
            %s::timestamptz AS current_start,
            %s::timestamptz AS current_end,
            %s::uuid        AS sale_stage_id,
            %s::uuid        AS lost_stage_id,
            %s::text        AS open_status,
            %s::uuid[]      AS user_ids,
            %s::text[]      AS product_types,
            %s::uuid[]      AS scope_user_ids,
            now()           AS as_of
    ),
    scoped AS (
        SELECT
            c.id,
            c.tenant_id,
            c.created_at,
            c.owner,
            c.assigned_user_id,
            c.source,
            c.city,
            c.stage_id,
            c.follow_up_at,
            c.sale_at,
            c.closed_at,
            c.final_price,
            c.created_at >= p.current_start AS in_cohort,
            c.status = p.open_status AS is_open,
            (
                p.sale_stage_id IS NOT NULL
                AND c.stage_id = p.sale_stage_id
            ) AS in_sale_stage,
            (
                p.lost_stage_id IS NOT NULL
                AND c.stage_id = p.lost_stage_id
            ) AS in_lost_stage,
            (
                p.sale_stage_id IS NOT NULL
                AND c.stage_id = p.sale_stage_id
                AND c.sale_at >= p.current_start
                AND c.sale_at <= p.current_end
            ) AS sold_in_window,
            (
                p.sale_stage_id IS NOT NULL
                AND c.stage_id = p.sale_stage_id
                AND c.sale_at >= p.previous_start
                AND c.sale_at < p.current_start
            ) AS sold_before
        FROM {_CONTACTS_TABLE} c
        CROSS JOIN params p
        WHERE c.tenant_id = %s
          AND c.deleted_at IS NULL
          AND c.created_at >= p.previous_start
          AND c.created_at <= p.current_end
          -- A NULL list means "no filter"; an empty one would match nothing,
          -- so the caller normalises empties to NULL before binding.
          AND (p.user_ids IS NULL OR c.assigned_user_id = ANY(p.user_ids))
          -- Role visibility: an admin binds NULL (every lead of the tenant), a
          -- manager or a user binds the assignees they may read. This is applied
          -- before any count, so the cards and the tables narrow together.
          AND (p.scope_user_ids IS NULL OR c.assigned_user_id = ANY(p.scope_user_ids))
          -- Product groups narrow by what the quote asked for, not by which
          -- product the product table happens to credit the lead to. A lead
          -- with several lines stays one lead however many groups it matches.
          AND (
              p.product_types IS NULL
              OR EXISTS (
                  SELECT 1
                  FROM {_LINES_TABLE} l
                  WHERE l.tenant_id = c.tenant_id
                    AND l.contact_id = c.id
                    AND l.product_type = ANY(p.product_types)
              )
          )
    )
"""

# The four cards plus the two health facts, in one pass. "Active" is a snapshot
# of the cohort today, so it carries no previous-window counterpart; the other
# three are flows and do.
_METRICS_SQL = """
    SELECT
        COUNT(*) FILTER (WHERE s.in_cohort)::int AS leads,
        COUNT(*) FILTER (WHERE NOT s.in_cohort)::int AS previous_leads,
        COUNT(*) FILTER (WHERE s.in_cohort AND s.is_open)::int AS active,
        COUNT(*) FILTER (WHERE s.in_cohort AND s.sold_in_window)::int AS sale,
        COUNT(*) FILTER (WHERE NOT s.in_cohort AND s.sold_before)::int AS previous_sale,
        COUNT(*) FILTER (
            WHERE s.in_cohort AND NOT s.is_open AND NOT s.in_sale_stage
        )::int AS lost,
        COUNT(*) FILTER (
            WHERE NOT s.in_cohort AND NOT s.is_open AND NOT s.in_sale_stage
        )::int AS previous_lost,
        COALESCE(
            SUM(s.final_price) FILTER (WHERE s.in_cohort AND s.sold_in_window),
            0
        )::float8 AS won_value,
        COUNT(*) FILTER (
            WHERE s.in_cohort
              AND s.is_open
              AND s.follow_up_at IS NOT NULL
              AND s.follow_up_at < (SELECT as_of FROM params)
        )::int AS overdue_follow_ups
    FROM scoped s
"""

# Team performance. A lead is credited to its assignee; the label is the user's
# current name so a rename does not split the row, falling back to the e-mail (as
# the users service does) and then to ``contacts.owner``, which covers leads
# captured before the tenant assigned anybody. A lead with neither lands in one
# "Unassigned" row rather than a NULL key.
_OWNER_BREAKDOWN_SQL = f"""
    SELECT
        CASE
            WHEN s.assigned_user_id IS NOT NULL THEN s.assigned_user_id::text
            WHEN NULLIF(btrim(s.owner), '') IS NOT NULL
                THEN 'owner:' || lower(btrim(s.owner))
            ELSE 'owner:none'
        END AS dim_key,
        MIN(
            COALESCE(
                NULLIF(btrim(u.name), ''),
                NULLIF(btrim(u.email), ''),
                NULLIF(btrim(s.owner), ''),
                '{UNASSIGNED_OWNER_LABEL}'
            )
        ) AS dim_label,
        NULL::text AS dim_sublabel,
        COUNT(*)::int AS leads,
        COUNT(*) FILTER (WHERE s.is_open)::int AS active,
        COUNT(*) FILTER (WHERE NOT s.is_open)::int AS closed,
        COUNT(*) FILTER (WHERE s.sold_in_window)::int AS sale
    FROM scoped s
    LEFT JOIN {_USERS_TABLE} u
           ON u.id = s.assigned_user_id
          AND u.tenant_id = s.tenant_id
    WHERE s.in_cohort
    GROUP BY 1
    ORDER BY leads DESC, dim_label
"""

# Source performance. ``contacts.source`` stores the option *name* it was
# captured with (``lead_sources`` is the picker, not a FK), so the stored name is
# the group; the key folds case and stray spaces so two spellings of one channel
# cannot become two rows. A blank name still gets a row instead of a NULL key.
_SOURCE_BREAKDOWN_SQL = f"""
    SELECT
        'source:' || lower(
            COALESCE(NULLIF(btrim(s.source), ''), '{UNKNOWN_SOURCE_LABEL}')
        ) AS dim_key,
        MIN(COALESCE(NULLIF(btrim(s.source), ''), '{UNKNOWN_SOURCE_LABEL}')) AS dim_label,
        NULL::text AS dim_sublabel,
        COUNT(*)::int AS leads,
        COUNT(*) FILTER (WHERE s.is_open)::int AS active,
        COUNT(*) FILTER (WHERE NOT s.is_open)::int AS closed,
        COUNT(*) FILTER (WHERE s.sold_in_window)::int AS sale
    FROM scoped s
    WHERE s.in_cohort
    GROUP BY 1
    ORDER BY leads DESC, dim_label
"""

# City performance. ``contacts.city`` is free text and nullable, so a lead
# captured without one still gets a row instead of dropping out of the total.
_CITY_BREAKDOWN_SQL = f"""
    SELECT
        'city:' || lower(
            COALESCE(NULLIF(btrim(s.city), ''), '{UNKNOWN_CITY_LABEL}')
        ) AS dim_key,
        MIN(COALESCE(NULLIF(btrim(s.city), ''), '{UNKNOWN_CITY_LABEL}')) AS dim_label,
        NULL::text AS dim_sublabel,
        COUNT(*)::int AS leads,
        COUNT(*) FILTER (WHERE s.is_open)::int AS active,
        COUNT(*) FILTER (WHERE NOT s.is_open)::int AS closed,
        COUNT(*) FILTER (WHERE s.sold_in_window)::int AS sale
    FROM scoped s
    WHERE s.in_cohort
    GROUP BY 1
    ORDER BY leads DESC, dim_label
"""

# Product performance. A lead is credited to the product on its quote; a lead
# that asked for several things at once becomes one "Custom" row instead of
# appearing in every line it carries, which is what keeps this table's total
# equal to the Total Leads card. An empty quote gets its own row for the same
# reason. When the report is narrowed to catalogue groups, only the matching
# lines are considered, so the table never credits a filtered lead to a group
# the filter excludes.
_PRODUCT_BREAKDOWN_SQL = f"""
    , attributed AS (
        SELECT
            s.is_open,
            s.sold_in_window,
            lines.line_count,
            lines.first_product_id,
            lines.first_name,
            lines.first_type
        FROM scoped s
        CROSS JOIN params p
        LEFT JOIN LATERAL (
            SELECT
                COUNT(*)::int AS line_count,
                (array_agg(l.product_id ORDER BY l.position, l.id))[1] AS first_product_id,
                (array_agg(l.name ORDER BY l.position, l.id))[1] AS first_name,
                (array_agg(l.product_type ORDER BY l.position, l.id))[1] AS first_type
            FROM {_LINES_TABLE} l
            WHERE l.tenant_id = s.tenant_id
              AND l.contact_id = s.id
              AND (
                  p.product_types IS NULL
                  OR l.product_type = ANY(p.product_types)
              )
        ) lines ON TRUE
        WHERE s.in_cohort
    )
    SELECT
        CASE
            WHEN a.line_count = 0 THEN '{NO_PRODUCT_ROW_KEY}'
            WHEN a.line_count > 1 THEN '{MULTI_PRODUCT_ROW_KEY}'
            WHEN a.first_product_id IS NOT NULL
                THEN '{PRODUCT_ROW_PREFIX}' || a.first_product_id::text
            ELSE '{CUSTOM_PRODUCT_ROW_PREFIX}' || lower(a.first_name)
        END AS dim_key,
        MIN(
            CASE
                WHEN a.line_count = 0 THEN '{NO_PRODUCT_ROW_LABEL}'
                WHEN a.line_count > 1 THEN '{MULTI_PRODUCT_ROW_LABEL}'
                ELSE a.first_name
            END
        ) AS dim_label,
        MIN(
            CASE
                WHEN a.line_count = 0 THEN NULL
                WHEN a.line_count > 1 THEN '{MULTI_PRODUCT_ROW_SUBLABEL}'
                ELSE a.first_type
            END
        ) AS dim_sublabel,
        COUNT(*)::int AS leads,
        COUNT(*) FILTER (WHERE a.is_open)::int AS active,
        COUNT(*) FILTER (WHERE NOT a.is_open)::int AS closed,
        COUNT(*) FILTER (WHERE a.sold_in_window)::int AS sale
    FROM attributed a
    GROUP BY 1
    ORDER BY leads DESC, dim_label
"""

# Open leads per stage. The Sale and Lost stages are excluded because a lead
# parked in either has left the open pipeline; leads with no stage fall into the
# ``open`` bucket so the card still accounts for every open lead.
# Extra parameter: the unassigned bucket key.
_STAGE_DISTRIBUTION_SQL = """
    SELECT COALESCE(s.stage_id::text, %s) AS bucket_key,
           COUNT(*)::int AS lead_count
    FROM scoped s
    WHERE s.in_cohort
      AND s.is_open
      AND NOT s.in_sale_stage
      AND NOT s.in_lost_stage
    GROUP BY 1
"""

# How long the cohort's open leads have been waiting, measured from
# ``created_at`` so the buckets always add up to the Active card.
_AGEING_SQL = f"""
    SELECT aged.bucket, COUNT(*)::int AS lead_count
    FROM (
        SELECT CASE
            WHEN p.as_of - s.created_at < interval '8 days' THEN '{AGE_BUCKET_0_7}'
            WHEN p.as_of - s.created_at < interval '15 days' THEN '{AGE_BUCKET_8_14}'
            WHEN p.as_of - s.created_at < interval '31 days' THEN '{AGE_BUCKET_15_30}'
            ELSE '{AGE_BUCKET_31_PLUS}'
        END AS bucket
        FROM scoped s
        CROSS JOIN params p
        WHERE s.in_cohort
          AND s.is_open
    ) aged
    GROUP BY aged.bucket
"""

# Lead flow by month. Leads are bucketed by the month they were captured; sales
# and losses by the month the event actually happened, which is what makes the
# chart read as "what happened in March" rather than "how March's cohort ended".
# Months are truncated in UTC and returned as naive timestamps so the browser can
# label them in the viewer's own zone without shifting the bucket by a day.
# Extra parameters: current_start, current_end.
_TREND_SQL = """
    , buckets AS (
        SELECT generate_series(
            date_trunc('month', %s::timestamptz AT TIME ZONE 'UTC'),
            date_trunc('month', %s::timestamptz AT TIME ZONE 'UTC'),
            interval '1 month'
        ) AS period_start
    ),
    created AS (
        SELECT
            date_trunc('month', s.created_at AT TIME ZONE 'UTC') AS period_start,
            COUNT(*)::int AS lead_count
        FROM scoped s
        WHERE s.in_cohort
        GROUP BY 1
    ),
    sold AS (
        SELECT
            date_trunc('month', s.sale_at AT TIME ZONE 'UTC') AS period_start,
            COUNT(*)::int AS sale_count
        FROM scoped s
        WHERE s.sold_in_window
        GROUP BY 1
    ),
    lost AS (
        SELECT
            date_trunc('month', s.closed_at AT TIME ZONE 'UTC') AS period_start,
            COUNT(*)::int AS lost_count
        FROM scoped s
        WHERE s.in_cohort
          AND NOT s.is_open
          AND NOT s.in_sale_stage
        GROUP BY 1
    )
    SELECT
        b.period_start,
        COALESCE(c.lead_count, 0)::int AS leads,
        COALESCE(v.sale_count, 0)::int AS sales,
        COALESCE(x.lost_count, 0)::int AS lost
    FROM buckets b
    LEFT JOIN created c ON c.period_start = b.period_start
    LEFT JOIN sold v ON v.period_start = b.period_start
    LEFT JOIN lost x ON x.period_start = b.period_start
    ORDER BY b.period_start
"""


@dataclass(frozen=True)
class LeadReportRows:
    """The raw result rows of one report scan, before any shaping."""

    metrics: Mapping[str, Any]
    owners: Sequence[Mapping[str, Any]]
    sources: Sequence[Mapping[str, Any]]
    products: Sequence[Mapping[str, Any]]
    cities: Sequence[Mapping[str, Any]]
    stages: Sequence[Mapping[str, Any]]
    ageing: Sequence[Mapping[str, Any]]
    trend: Sequence[Mapping[str, Any]]


def _cohort_params(
    window: DateWindow,
    tenant_id: str,
    *,
    sale_stage_id: Any,
    lost_stage_id: Any,
    filters: ReportFilters,
    visible_user_ids: Sequence[UUID] | None = None,
) -> tuple[Any, ...]:
    """The shared ``_COHORT_CTE`` parameters, in declaration order."""
    return (
        window.previous_start,
        window.start,
        window.end,
        sale_stage_id,
        lost_stage_id,
        LEAD_STATUS_OPEN,
        # Empty filters are bound as NULL, which the CTE reads as "no filter".
        list(filters.user_ids) or None,
        list(filters.product_types) or None,
        # ``None`` here is "may read the whole tenant", which for an admin is
        # exactly right; a plain user's own id is a one-element list.
        None if visible_user_ids is None else [str(uid) for uid in visible_user_ids],
        tenant_id,
    )


async def _fetch_all(
    cur: AsyncCursor,
    sql: str,
    params: tuple[Any, ...],
) -> list[Mapping[str, Any]]:
    """Run one statement and return its rows as plain mappings."""
    await cur.execute(sql, params)
    return [dict(row) for row in await cur.fetchall()]


async def fetch_report_rows(
    cur: AsyncCursor,
    tenant_id: str,
    window: DateWindow,
    *,
    sale_stage_id: Any,
    lost_stage_id: Any,
    filters: ReportFilters,
    visible_user_ids: Sequence[UUID] | None = None,
) -> LeadReportRows:
    """Run every statement of the report over one cohort.

    One cursor for all of them: the statements share the ``_COHORT_CTE``
    prologue, so they must be read from the same connection to describe the same
    instant.
    """
    params = _cohort_params(
        window,
        tenant_id,
        sale_stage_id=sale_stage_id,
        lost_stage_id=lost_stage_id,
        filters=filters,
        visible_user_ids=visible_user_ids,
    )

    await cur.execute(_COHORT_CTE + _METRICS_SQL, params)
    metrics = await cur.fetchone()

    return LeadReportRows(
        metrics=dict(metrics) if metrics is not None else {},
        owners=await _fetch_all(cur, _COHORT_CTE + _OWNER_BREAKDOWN_SQL, params),
        sources=await _fetch_all(cur, _COHORT_CTE + _SOURCE_BREAKDOWN_SQL, params),
        products=await _fetch_all(cur, _COHORT_CTE + _PRODUCT_BREAKDOWN_SQL, params),
        cities=await _fetch_all(cur, _COHORT_CTE + _CITY_BREAKDOWN_SQL, params),
        stages=await _fetch_all(
            cur,
            _COHORT_CTE + _STAGE_DISTRIBUTION_SQL,
            params + (UNASSIGNED_BUCKET_KEY,),
        ),
        ageing=await _fetch_all(cur, _COHORT_CTE + _AGEING_SQL, params),
        trend=await _fetch_all(
            cur,
            _COHORT_CTE + _TREND_SQL,
            params + (window.start, window.end),
        ),
    )


# The user picker's options. Deliberately not scoped to the window or to the
# current filters: an option that disappears once it is picked would trap the
# screen in the first selection. ``users.name`` is nullable, so the e-mail is the
# fallback label the team screen already uses.
_USER_OPTIONS_SQL = """
    SELECT u.id::text AS value,
           COALESCE(NULLIF(btrim(u.name), ''), u.email) AS label
    FROM users u
    WHERE u.tenant_id = %s
    ORDER BY label, value
"""

_USER_OPTIONS_SCOPE_SQL = """
    SELECT u.id::text AS value,
           COALESCE(NULLIF(btrim(u.name), ''), u.email) AS label
    FROM users u
    WHERE u.tenant_id = %s
      AND u.id = ANY(%s::uuid[])
    ORDER BY label, value
"""


async def fetch_report_user_options(
    cur: AsyncCursor,
    tenant_id: str,
    visible_user_ids: Sequence[UUID] | None = None,
) -> list[Mapping[str, Any]]:
    """Every user the caller may filter by, as filter-bar options.

    A manager is offered their own team and a user only themselves, so the
    picker can never name a colleague whose leads the caller cannot open.
    """
    if visible_user_ids is None:
        return await _fetch_all(cur, _USER_OPTIONS_SQL, (tenant_id,))
    return await _fetch_all(
        cur,
        _USER_OPTIONS_SCOPE_SQL,
        (tenant_id, [str(user_id) for user_id in visible_user_ids]),
    )

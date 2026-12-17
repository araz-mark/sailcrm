"""Form intake and lead management.

Writes commit here — routers stay thin and never touch the database directly.
Raw psycopg like ``services/users``: the ORM classes under
``libs/contracts/models`` exist so Alembic can see the tables, not as a query
layer.

Design notes worth keeping in mind when editing:

* A submission is written before anything else, then its lead in the same
  transaction, so there is never an enquiry without a pipeline row.
* Spam is stored, not dropped. ``honeypot_filled``, a sub-second fill time and a
  reCAPTCHA v3 score below ``RECAPTCHA_SCORE_MIN`` file the lead under ``spam``:
  the visitor still sees a success message, but the row stays measurable and
  recoverable if the threshold was wrong. A submission whose token is missing,
  unscorable or unverifiable is stored *unscored* rather than labelled spam:
  losing a genuine enquiry is the worse failure.
* The verdict is returned to the browser as ``accepted`` (see
  ``LeadIntakeResponse``), because the site's GA4 conversion must be gated on
  our own answer rather than on the HTTP status — the thank-you is the same
  either way.
* The raw reCAPTCHA token is never stored. The verdict (score, action, reason)
  is folded into the ``payload`` evidence instead, which is what staff need and
  what a token can no longer tell them once Google has answered.
* Only the idempotency key de-duplicates. Repeat enquiries from the same
  person on the same page on different days are separate leads on purpose —
  the database should record what happened, and merging is a dashboard
  decision, not an intake one.
* Staff may correct the normalised projection of an enquiry (a mistyped email,
  a reclassified sector). Those updates touch ``form_submissions`` columns but
  never its ``payload``, which stays the verbatim evidence of what was sent.
* A service page answers "who is this" better than its form does: intake seeds
  ``leads.role`` and the submission's sector from the page path (see
  ``domain/site_taxonomy``). Pages that ask the visitor, like contact and about,
  keep the submitted sector and leave the role empty.
* The forms collect no address, so the visitor's city is resolved from their IP
  at intake (``libs/integrations/geoip``) and stored on the submission. When it
  resolves, it also seeds ``leads.city`` so the prospect is filed where they are
  from; an edit that leaves ``city`` untouched fills an empty one from the same
  answer, and never overwrites a value staff typed. It is enrichment only: an
  unresolved address stores NULL and the enquiry is still accepted.
"""

import asyncio
import math
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence
from uuid import UUID

from psycopg import errors as psycopg_errors
from psycopg.types.json import Jsonb

from backend.libs.attribution import build_touch, classify_touch
from backend.libs.cache import store as cache
from backend.libs.cache.list_revision import (
    current_revision,
    invalidate_crm_lists,
    list_cache_key,
)
from backend.libs.common.exceptions import (
    BusinessLogicException,
    ErrorCode,
    ValidationException,
)
from backend.libs.common.logging import get_logger
from backend.libs.common.utils import DataValidator, hash_client_ip, normalise_phone
from backend.libs.contracts.models.form_submission import (
    FORM_KEYS,
    MAX_SERVICES,
    SUBMISSION_DETAIL_COLUMNS,
    SUBMISSION_LIST_COLUMNS,
    serialize_submission,
)
from backend.libs.contracts.models.lead import (
    LEAD_PUBLIC_COLUMNS,
    LeadOpenStatus,
    LeadPriority,
    LeadStage,
    serialize_lead,
)
from backend.libs.contracts.models.user import UserStatus
from backend.libs.db.connection import get_db_connection
from backend.libs.integrations.geoip import resolve_client_location
from backend.libs.security import recaptcha as recaptcha_verifier
from backend.services.forms.src.domain.schemas import LeadIntakeRequest
from backend.services.forms.src.domain.site_taxonomy import (
    normalise_sector,
    profile_for_page,
)
from backend.libs.common.background import spawn
from backend.services.forms.src.services.attribution_service import (
    record_submission_attribution,
)
from backend.services.forms.src.services.dashboard_service import (
    invalidate_followup_queue,
)
from backend.services.forms.src.services.stage_service import get_stage_service
from backend.services.forms.src.services.source_service import get_source_service
from backend.services.notifications.src.services.notification_service import (
    notify_lead_assigned,
    notify_lead_created,
    publish_lead_changed,
)

logger = get_logger(__name__)

# Distinguishes "field not sent" from "field sent as null" on a partial update.
# Public because the router builds the argument that carries it.
UNSET = object()

# A form completed faster than this was not completed by a person reading it.
# Generous on purpose: the cost of a false positive is one spam-labelled lead
# that staff can still open and re-triage.
MIN_FILL_MS = 1200

# Pill values are option slugs rendered by the site templates ("locum-gps",
# "60-day-capital-gains-tax-return"). The pattern is checked rather than an
# allowlist of every option: adding a service to a page must not need a
# backend deploy, and a tampered value still cannot store arbitrary text.
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SLUG_MAX_LEN = 60

# Tags are free-form labels staff type, so they are trimmed and de-duplicated
# rather than slug-validated; both caps keep one row from growing unbounded.
_TAG_MAX_LEN = 40
MAX_TAGS = 20

# Leads list cache: the hottest staff read, cached per filter shape as JSON in
# Redis under the shared CRM list revision (see libs/cache/list_revision.py).
# Writes bump the revision, so the TTL is only the staleness ceiling for
# writers that do not invalidate.
LIST_CACHE_TTL_SECONDS = max(1, int(os.getenv("LEADS_LIST_CACHE_TTL_SECONDS", "45")))
_LIST_CACHE_NAMESPACE = "forms:submissions"


def lead_search_clause(search: str) -> tuple[str, List[Any]]:
    """SQL predicate and parameters for the leads search box.

    Matches what staff paste: email, first/last name (individually or as
    "First Last"), practice name, and either telephone column. Every branch has
    a trigram GIN index (migration 0017), so the predicate stays a bitmap index
    scan rather than a sequential scan per keystroke.
    """
    pattern = f"%{search.strip()}%"
    clause = (
        "(fs.email ILIKE %s"
        " OR fs.first_name ILIKE %s"
        " OR fs.last_name ILIKE %s"
        " OR (fs.first_name || ' ' || fs.last_name) ILIKE %s"
        " OR fs.practice_name ILIKE %s"
        " OR fs.telephone ILIKE %s"
        " OR fs.telephone_raw ILIKE %s)"
    )
    return clause, [pattern] * 7


def build_submission_filter(
    *,
    form_key: Optional[str] = None,
    stage: Optional[str] = None,
    source_page: Optional[str] = None,
    search: Optional[str] = None,
    created_from: Optional[Any] = None,
    created_to: Optional[Any] = None,
    include_spam: bool = False,
) -> tuple[str, List[Any]]:
    """WHERE clause selecting a page of submissions, and its parameters."""
    where: List[str] = []
    values: List[Any] = []

    if form_key:
        where.append("fs.form_key = %s")
        values.append(form_key)
    if source_page:
        where.append("fs.source_page = %s")
        values.append(source_page)
    if stage is not None:
        where.append("l.stage = %s")
        values.append(stage)
    elif not include_spam:
        # Spam is kept for reporting but must not clutter the work queue.
        where.append("l.stage <> %s")
        values.append(LeadStage.SPAM.value)
    if search and search.strip():
        clause, search_values = lead_search_clause(search)
        where.append(clause)
        values.extend(search_values)
    if created_from is not None:
        where.append("fs.created_at >= %s")
        values.append(created_from)
    if created_to is not None:
        where.append("fs.created_at <= %s")
        values.append(created_to)

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    return where_sql, values


def _moment_key(value: Any) -> str:
    """Stable cache-key fragment for a timestamp parameter."""
    if value is None:
        return "-"
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _submissions_cache_key(
    *,
    revision: int,
    page: int,
    page_size: int,
    form_key: Optional[str],
    stage: Optional[str],
    source_page: Optional[str],
    search: Optional[str],
    created_from: Optional[Any],
    created_to: Optional[Any],
    include_spam: bool,
) -> str:
    # ILIKE is case-insensitive, so "Alex" and "alex" share one cache entry.
    normalised_search = (search or "").strip().lower() or "-"
    return list_cache_key(
        _LIST_CACHE_NAMESPACE,
        revision,
        "p", page,
        "n", page_size,
        "fk", form_key or "-",
        "st", "*" if stage is None else stage,
        "sp", source_page or "-",
        "q", normalised_search,
        "df", _moment_key(created_from),
        "dt", _moment_key(created_to),
        "spam", int(bool(include_spam)),
    )


def _normalise_phone(raw: str) -> Optional[str]:
    """Return E.164 for a dialable number, else ``None``.

    ``None`` is not an error: a lead with a typo'd number is still worth
    keeping, so ``telephone_raw`` is always stored and the normalised column is
    simply left empty. The logic is shared with booking (``libs/common/utils``)
    so both writers de-duplicate on the same key.
    """
    return normalise_phone(raw, region="GB")


def _hash_client_ip(client_ip: Optional[str]) -> Optional[str]:
    """Salted digest of the caller's address.

    Never store the raw address: a hash is enough to spot a burst from one
    source, and the HMAC key is a deployment secret so the digest cannot be
    reversed by enumerating the IPv4 space. Shared with booking through
    ``libs/common/utils`` so both writers hash on the same key.
    """
    return hash_client_ip(client_ip)


def _clean_slug(value: str, *, field: str) -> str:
    """Validate one option value emitted by the site templates."""
    slug = (value or "").strip().lower()
    if not slug:
        raise ValidationException(
            f"{field} cannot be empty",
            error_code=ErrorCode.REQUIRED_FIELD_MISSING,
            field=field,
        )
    if len(slug) > _SLUG_MAX_LEN or not _SLUG_RE.match(slug):
        raise ValidationException(
            f"{field} is not a valid option",
            error_code=ErrorCode.INVALID_VALUE,
            field=field,
        )
    return slug


def _clean_sector(value: str) -> str:
    """Validate a sector, accepting the labels older markup posted."""
    return _clean_slug(normalise_sector(value), field="sector")


def _clean_services(values: Any) -> List[str]:
    """Validate, de-duplicate and cap the multi-select option slugs."""
    cleaned: List[str] = []
    for value in values or []:
        slug = _clean_slug(str(value), field="services")
        if slug not in cleaned:
            cleaned.append(slug)
    if len(cleaned) > MAX_SERVICES:
        raise ValidationException(
            f"At most {MAX_SERVICES} services per lead",
            error_code=ErrorCode.INVALID_VALUE,
            field="services",
        )
    return cleaned


def _clean_optional_text(value: Any) -> Optional[str]:
    """Trim a staff-edited value; empty means "clear" and is stored as NULL."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _required_text(value: Any, *, field: str, label: str) -> str:
    """Trim a required contact field, rejecting a cleared value."""
    text = "" if value is None else str(value).strip()
    if not text:
        raise ValidationException(
            f"{label} cannot be empty",
            error_code=ErrorCode.REQUIRED_FIELD_MISSING,
            field=field,
        )
    return text


def spam_signals(
    *,
    honeypot_filled: bool,
    submitted_in_ms: Optional[int],
    verdict: Any,
) -> List[str]:
    """Name every signal that files one enquiry under the spam stage.

    Three independent signals: the hidden ``company`` input was filled, the
    form was completed faster than a person could read it, or reCAPTCHA graded
    the token below ``RECAPTCHA_SCORE_MIN``. The names are what staff read back
    in the lead drawer and what the list badges on, so they are stable slugs
    rather than prose.

    The verdict only counts when Google actually answered. ``skipped`` (no
    secret configured), ``unavailable`` (verifier unreachable, missing score)
    and a missing token are all *unscored*, so they must never accuse the
    visitor: a blocked script or a slow Google would otherwise silence genuine
    enquiries.
    """
    signals: List[str] = []
    if honeypot_filled:
        signals.append("honeypot")
    if submitted_in_ms is not None and submitted_in_ms < MIN_FILL_MS:
        signals.append("too-fast")
    if not (verdict.verified or verdict.skipped or verdict.unavailable):
        # The reason is the rejection Google gave ("low-score",
        # "action-mismatch", its error codes), capped to the column width.
        signals.append((verdict.reason or "recaptcha")[:60])
    return signals


def is_bot_submission(
    *,
    honeypot_filled: bool,
    submitted_in_ms: Optional[int],
    verdict: Any,
) -> bool:
    """Decide whether one enquiry is filed under the spam stage.

    True when ``spam_signals`` names at least one reason. Pure on purpose: the
    policy is the one thing here worth testing without a database or a network.
    """
    return bool(
        spam_signals(
            honeypot_filled=honeypot_filled,
            submitted_in_ms=submitted_in_ms,
            verdict=verdict,
        )
    )


def recaptcha_evidence(verdict: Any) -> Dict[str, Any]:
    """The reCAPTCHA facts worth storing beside the verdict in ``payload``.

    ``verified`` is deliberately ``NULL`` when Google was never asked (no
    token, no secret, unreachable): the row is *unscored*, which the drawer
    must not read as a score of zero. The reason is kept for those cases too —
    "missing-token" explains an unscored lead better than a blank.
    """
    scored = not (verdict.skipped or verdict.unavailable)
    return {
        "score": verdict.score,
        "verified": verdict.verified if scored else None,
        "reason": verdict.reason or None,
        "hostname": verdict.hostname,
    }


class SubmissionService:
    """Intake, read-back and pipeline updates for website enquiries."""

    def __init__(self, assess_recaptcha: Optional[Any] = None) -> None:
        """``assess_recaptcha`` is injectable so tests can score without Google.

        The default is ``libs/security/recaptcha.assess``: same verdict as the
        booking confirm, except that an unverifiable token is reported rather
        than refused.
        """
        self._assess_recaptcha = assess_recaptcha or recaptcha_verifier.assess

    # ---------------------------------------------------------------- intake

    async def create_submission(
        self,
        payload: LeadIntakeRequest,
        *,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        request_headers: Optional[Mapping[str, str]] = None,
    ) -> Dict[str, Any]:
        """Store one posted form and open its lead.

        Returns ``{received, id, lead_id, stage, accepted, duplicate}``. A
        reused idempotency key returns the original record with
        ``duplicate=True`` instead of an error, so a retried POST looks like
        success to the visitor and cannot create a second lead.

        ``request_headers`` is only read for the proxy's location headers (see
        ``libs/integrations/geoip``); the address itself arrives as ``client_ip``.
        """
        form_key = payload.form_key.strip()
        if form_key not in FORM_KEYS:
            raise ValidationException(
                "Unknown form",
                error_code=ErrorCode.INVALID_VALUE,
                field="form_key",
                details={"allowed": sorted(FORM_KEYS)},
            )

        source_page = payload.source_page.strip()
        if not source_page.startswith("/"):
            # The page path is server-rendered from ``page.path``, so this can
            # only mean the template or the API contract changed.
            raise ValidationException(
                "source_page must be a site path",
                error_code=ErrorCode.INVALID_FORMAT,
                field="source_page",
            )

        email = payload.email.strip().lower()
        email_check = DataValidator.validate_email_address(email)
        if not email_check.is_valid:
            raise ValidationException(
                "Please enter a valid email address",
                error_code=ErrorCode.INVALID_FORMAT,
                field="email",
                details={"reasons": email_check.errors},
            )

        telephone_raw = (payload.telephone or "").strip()
        telephone = _normalise_phone(telephone_raw)

        # The page knows its audience better than the form does. On a service
        # page the profile wins; elsewhere (contact, about, the medical hub)
        # the submitted sector is kept and the role stays empty.
        profile = profile_for_page(source_page)
        if profile:
            sector, role = profile.sector, profile.role
        else:
            sector = _clean_sector(payload.sector) if payload.sector else None
            role = None

        services = _clean_services(payload.services)

        # Two best-effort network hops, gathered so neither waits for the other
        # and both answer before the transaction opens: Google latency and a geo
        # lookup must never hold a row lock, and neither may cost us the enquiry
        # (the resolver returns ``None`` on every failure). ``allowed_actions`` is
        # the form-key enum: the site key is shared by every form, so a token
        # minted on one must not be replayable on another.
        verdict, location = await asyncio.gather(
            self._assess_recaptcha(
                payload.recaptcha_token,
                client_ip=client_ip,
                allowed_actions=FORM_KEYS,
            ),
            resolve_client_location(client_ip, headers=request_headers),
        )

        honeypot_filled = bool((payload.honeypot or "").strip())
        too_fast = (
            payload.submitted_in_ms is not None and payload.submitted_in_ms < MIN_FILL_MS
        )
        signals = spam_signals(
            honeypot_filled=honeypot_filled,
            submitted_in_ms=payload.submitted_in_ms,
            verdict=verdict,
        )
        # Staff own the pipeline (Settings → Stages): intake names its preferred
        # stage and the service falls back to the first active one when that row
        # was deleted, so editing the pipeline can never break the public form.
        # The slug is resolved inside the insert's own transaction below, which
        # saves a separate pooled connection and round trip.
        preferred_stage = LeadStage.SPAM.value if signals else LeadStage.NEW.value

        raw_payload = payload.model_dump(mode="json")
        # The token is single-use and has no evidentiary value once Google has
        # answered; the verdict that replaces it is what staff and a later
        # backfill actually need.
        raw_payload.pop("recaptcha_token", None)
        raw_payload["recaptcha"] = {
            "verified": verdict.verified,
            "skipped": verdict.skipped,
            "unavailable": verdict.unavailable,
            **verdict.details(),
        }

        practice_name = payload.practice_name.strip() if payload.practice_name else None
        recaptcha = recaptcha_evidence(verdict)

        columns = (
            "form_key, source_page, page_url, referrer, "
            "first_name, last_name, email, telephone, telephone_raw, "
            "practice_name, sector, message, services, extra, payload, "
            "honeypot_filled, submitted_in_ms, spam_signals, "
            "recaptcha_score, recaptcha_verified, recaptcha_reason, "
            "recaptcha_hostname, client_ip_hash, client_city, client_region, "
            "client_country_code, client_geo_source, user_agent, idempotency_key"
        )
        values = (
            form_key,
            source_page,
            # Empty strings are normalised to NULL so "not provided" has one
            # representation in the table.
            payload.page_url or None,
            payload.referrer or None,
            payload.first_name.strip(),
            payload.last_name.strip(),
            email,
            telephone,
            telephone_raw,
            practice_name,
            sector,
            payload.message or None,
            services,
            Jsonb(payload.extra or {}),
            Jsonb(raw_payload),
            honeypot_filled,
            payload.submitted_in_ms,
            signals,
            recaptcha["score"],
            recaptcha["verified"],
            recaptcha["reason"],
            recaptcha["hostname"],
            _hash_client_ip(client_ip),
            # Where the visitor was, resolved from the address above. NULL is a
            # normal outcome (private address, provider throttled), not an error.
            location.city if location else None,
            location.region if location else None,
            location.country_code if location else None,
            location.source if location else None,
            user_agent[:400] if user_agent else None,
            payload.idempotency_key,
        )
        placeholders = ", ".join(["%s"] * len(values))

        attribution: Dict[str, Any] = {}
        lead_source: Optional[str] = None

        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    # Cheap pre-check: the common duplicate is a browser retry,
                    # which reaches this branch and never raises.
                    existing = await self._find_existing(cur, payload.idempotency_key)
                    if existing:
                        logger.info(
                            "Duplicate submission ignored: form=%s key=%s",
                            form_key,
                            payload.idempotency_key,
                        )
                        return {
                            **existing,
                            "received": True,
                            "duplicate": True,
                            "accepted": self._accepted(existing["stage"]),
                        }

                    await cur.execute(
                        f"""
                        INSERT INTO form_submissions ({columns})
                        VALUES ({placeholders})
                        RETURNING id
                        """,
                        values,
                    )
                    submission = await cur.fetchone()

                    # One touch describes the visit, whichever writer reaches
                    # it first. The landing record is authoritative; the posted
                    # page URL and referrer are the fallback for a visit that
                    # never granted analytics consent (those two fields are
                    # part of the enquiry itself). Only a source the staff
                    # catalogue already owns becomes ``leads.source``.
                    touch = build_touch(
                        landing=payload.landing,
                        url=payload.page_url,
                        referrer=payload.referrer,
                    )
                    classification = classify_touch(touch)

                    # The stage and the source are looked up on this same
                    # cursor: one transaction, no extra connection. A source
                    # the staff catalogue does not own stays NULL.
                    stage = await get_stage_service().resolve_stage_with(
                        cur, preferred_stage
                    )
                    await cur.execute(
                        """
                        INSERT INTO leads
                            (submission_id, stage, form_key, source_page, role,
                             source, business_name, city)
                        VALUES (
                            %s, %s, %s, %s, %s,
                            (SELECT slug FROM lead_sources WHERE slug = %s),
                            %s, %s
                        )
                        RETURNING id, stage, source
                        """,
                        (
                            submission["id"],
                            stage,
                            form_key,
                            source_page,
                            role,
                            classification.lead_source_slug,
                            # "Practice name" on the form is the business the
                            # lead card is about, so the CRM shows it without
                            # staff opening the submission detail.
                            practice_name,
                            # Seed the lead's editable city from the resolved
                            # location; NULL when the lookup could not answer.
                            location.city if location else None,
                        ),
                    )
                    lead = await cur.fetchone()
                    lead_source = lead["source"]

                    # Attribution may never cost us the enquiry: the tracking
                    # writes sit in a savepoint, so a failure rolls back only
                    # the journey link and the submission still commits.
                    try:
                        async with conn.transaction():
                            async with conn.cursor() as attribution_cur:
                                attribution = await record_submission_attribution(
                                    attribution_cur,
                                    submission_id=submission["id"],
                                    lead_id=lead["id"],
                                    visitor_id=payload.visitor_id,
                                    session_id=payload.session_id,
                                    page_view_id=payload.page_view_id,
                                    touch=touch,
                                    classification=classification,
                                    occurred_at=datetime.now(timezone.utc),
                                )
                    except Exception:  # tracking must never break intake
                        attribution = {"linked": False, "reason": "error"}
                        logger.exception(
                            "Tracking attribution failed: submission=%s",
                            submission["id"],
                        )
                await conn.commit()
        except psycopg_errors.UniqueViolation:
            # Race with a concurrent retry: the other request won, so answer
            # with its record rather than a 409.
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    existing = await self._find_existing(cur, payload.idempotency_key)
            if existing:
                return {
                    **existing,
                    "received": True,
                    "duplicate": True,
                    "accepted": self._accepted(existing["stage"]),
                }
            raise

        # A new lead changes every cached leads page immediately; bump the
        # list revision before replying so the next read rebuilds.
        await invalidate_crm_lists()

        if signals:
            logger.warning(
                "Spam-labelled submission stored: form=%s page=%s stage=%s "
                "signals=%s honeypot=%s too_fast=%s recaptcha=%s",
                form_key,
                source_page,
                stage,
                ",".join(signals),
                honeypot_filled,
                too_fast,
                verdict.details(),
            )
        else:
            logger.info(
                "Lead captured: form=%s page=%s sector=%s role=%s id=%s source=%s "
                "city=%s attribution=%s",
                form_key,
                source_page,
                sector,
                role,
                lead["id"],
                lead_source or "-",
                location.describe() if location else "-",
                attribution,
            )

        # The notification is a latency bonus, never part of intake: the helper
        # owns its connection, swallows its own errors and stores its rows
        # itself. Spam-labelled enquiries are stored but not announced. It runs
        # in the background so the visitor's response never waits on the bell
        # queries or the mail API.
        if not signals and self._accepted(lead["stage"]):
            spawn(
                notify_lead_created(str(lead["id"])),
                name=f"notify-lead-{lead['id']}",
            )

        return {
            "received": True,
            "id": str(submission["id"]),
            "lead_id": str(lead["id"]),
            "stage": str(lead["stage"]),
            "duplicate": False,
            "accepted": not signals,
        }

    # Whether a stored enquiry counts as an accepted one. Only the platform's
    # own spam slug can say no: a stage staff renamed is still the same stage.
    @staticmethod
    def _accepted(stage: Any) -> bool:
        return str(stage) != LeadStage.SPAM.value

    @staticmethod
    async def _find_existing(cur: Any, idempotency_key: str) -> Optional[Dict[str, Any]]:
        """Look up the submission a repeated POST is replaying."""
        await cur.execute(
            """
            SELECT fs.id, l.id AS lead_id, l.stage
            FROM form_submissions fs
            JOIN leads l ON l.submission_id = fs.id
            WHERE fs.idempotency_key = %s
            """,
            (idempotency_key,),
        )
        row = await cur.fetchone()
        if not row:
            return None
        return {
            "id": str(row["id"]),
            "lead_id": str(row["lead_id"]),
            "stage": str(row["stage"]),
        }

    # ----------------------------------------------------------------- reads

    async def list_submissions(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        form_key: Optional[str] = None,
        stage: Optional[str] = None,
        source_page: Optional[str] = None,
        search: Optional[str] = None,
        created_from: Optional[Any] = None,
        created_to: Optional[Any] = None,
        include_spam: bool = False,
    ) -> Dict[str, Any]:
        """Return a page of submissions with their lead state.

        Cache-aside in Redis keyed by the shared CRM list revision, so a warm
        page costs one ``GET`` instead of a trip to the database. Any write
        that changes a lead bumps the revision (see libs/cache/list_revision).
        """
        where_sql, values = build_submission_filter(
            form_key=form_key,
            stage=stage,
            source_page=source_page,
            search=search,
            created_from=created_from,
            created_to=created_to,
            include_spam=include_spam,
        )

        revision = await current_revision()
        cache_key: Optional[str] = None
        if revision is not None:
            cache_key = _submissions_cache_key(
                revision=revision,
                page=page,
                page_size=page_size,
                form_key=form_key,
                stage=stage,
                source_page=source_page,
                search=search,
                created_from=created_from,
                created_to=created_to,
                include_spam=include_spam,
            )
            cached = await cache.get_json(cache_key)
            if cached is not None:
                try:
                    # Prove the entry still fits the contract before trusting
                    # it: a deploy that widened the payload must not serve a
                    # shape the current response model rejects.
                    from backend.services.forms.src.api.schemas import (
                        ListSubmissionsResponse,
                    )

                    ListSubmissionsResponse(**cached)
                    return cached
                except Exception:  # noqa: BLE001 - stale shape, rebuild
                    logger.warning(
                        "Cache entry %s no longer matches the submissions schema; rebuilding",
                        cache_key,
                    )

        async with get_db_connection(autocommit=True) as conn:
            async with conn.cursor() as cur:
                # ``count(*) OVER()`` rides along with the page: one scan and
                # one round trip instead of a COUNT query and then the page.
                await cur.execute(
                    f"""
                    SELECT {SUBMISSION_LIST_COLUMNS}, count(*) OVER() AS total_count
                    FROM form_submissions fs
                    JOIN leads l ON l.submission_id = fs.id
                    {where_sql}
                    ORDER BY fs.created_at DESC, fs.id DESC
                    LIMIT %s OFFSET %s
                    """,
                    tuple(values) + (page_size, (page - 1) * page_size),
                )
                rows = await cur.fetchall()

                if rows:
                    total = int(rows[0]["total_count"])
                elif page > 1:
                    # Past the last page the window carries no row to count;
                    # one COUNT answers how many pages exist.
                    await cur.execute(
                        f"""
                        SELECT count(*) AS total
                        FROM form_submissions fs
                        JOIN leads l ON l.submission_id = fs.id
                        {where_sql}
                        """,
                        tuple(values),
                    )
                    total_row = await cur.fetchone()
                    total = int(total_row["total"]) if total_row else 0
                else:
                    total = 0

        total_pages = math.ceil(total / page_size) if page_size else 0
        payload: Dict[str, Any] = {
            "items": [serialize_submission(row) for row in rows],
            "meta": {
                "page": page,
                "page_size": page_size,
                "total_items": total,
                "total_pages": total_pages,
                "has_next": page < total_pages,
                "has_prev": page > 1,
            },
        }
        if cache_key:
            try:
                from backend.services.forms.src.api.schemas import (
                    ListSubmissionsResponse,
                )

                serialisable = ListSubmissionsResponse(**payload).model_dump(mode="json")
            except Exception:  # noqa: BLE001 - never fail a read on cache concerns
                logger.warning(
                    "Submissions payload failed schema validation; not caching",
                    exc_info=True,
                )
            else:
                await cache.set_json(cache_key, serialisable, LIST_CACHE_TTL_SECONDS)
                payload = serialisable
        return payload

    async def get_submission(self, submission_id: str) -> Dict[str, Any]:
        """Return one submission in full, including the posted body."""
        async with get_db_connection(autocommit=True) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"""
                    SELECT {SUBMISSION_DETAIL_COLUMNS}
                    FROM form_submissions fs
                    LEFT JOIN leads l ON l.submission_id = fs.id
                    WHERE fs.id = %s
                    """,
                    (submission_id,),
                )
                row = await cur.fetchone()

        if not row:
            raise BusinessLogicException(
                "Submission not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
            )
        return serialize_submission(row)

    # --------------------------------------------------------------- pipeline

    async def get_lead(self, lead_id: str) -> Dict[str, Any]:
        """Return one lead row."""
        async with get_db_connection(autocommit=True) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {LEAD_PUBLIC_COLUMNS} FROM leads WHERE id = %s",
                    (lead_id,),
                )
                row = await cur.fetchone()

        if not row:
            raise BusinessLogicException(
                "Lead not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
            )
        return serialize_lead(row)

    async def update_lead(
        self,
        lead_id: str,
        *,
        actor_id: Optional[str] = None,
        stage: Optional[str] = None,
        source: Any = UNSET,
        owner: Any = UNSET,
        priority: Optional[LeadPriority] = None,
        open_status: Optional[LeadOpenStatus] = None,
        followup_date: Any = UNSET,
        tags: Any = UNSET,
        followers: Any = UNSET,
        role: Any = UNSET,
        business_name: Any = UNSET,
        street_address: Any = UNSET,
        city: Any = UNSET,
        postal_code: Any = UNSET,
        website: Any = UNSET,
        sector: Any = UNSET,
        services: Any = UNSET,
        first_name: Any = UNSET,
        last_name: Any = UNSET,
        email: Any = UNSET,
        telephone: Any = UNSET,
        message: Any = UNSET,
        form_key: Any = UNSET,
        source_page: Any = UNSET,
        page_url: Any = UNSET,
        referrer: Any = UNSET,
    ) -> Dict[str, Any]:
        """Move a lead through the pipeline and edit what staff maintain.

        Every optional argument distinguishes "not sent" from "sent as null"
        via the ``UNSET`` sentinel, so a stage-only edit never clears the owner
        and a follow-up date can be explicitly removed.

        The lead view edits one record, but it spans two tables: pipeline and
        business columns live on ``leads``, while the contact block and the
        attribution facts are the normalised projection of the enquiry on
        ``form_submissions``. Corrections are written there; the raw
        ``payload`` column is never rewritten, so "what the visitor actually
        sent" survives.

        Milestones are stamped here, never by the caller: entering ``won`` sets
        ``won_at``, ``cold_lead`` sets ``cold_lead_at`` and going ``inactive``
        sets ``closed_at``. ``COALESCE`` keeps the first occurrence, so moving a
        lead out of a stage and back does not rewrite its history.

        ``stage`` is a slug from ``lead_stages``; a stage that is missing or
        inactive is refused with a validation error rather than written into a
        column whose foreign key would reject it later. ``source`` works the
        same way against ``lead_sources``, except that ``null`` is a valid
        value: an unclassified lead simply carries no source.

        ``actor_id`` only feeds the realtime fan-out: it keeps the editor from
        being alerted about their own assignment, and lets the bell say who
        moved a lead. It never reaches a column.
        """
        lead_fields: List[str] = []
        lead_values: List[Any] = []
        submission_fields: List[str] = []
        submission_values: List[Any] = []

        # --------------------------------------------------------- pipeline
        if stage is not None:
            await get_stage_service().assert_usable(stage)
            lead_fields.append("stage = %s")
            lead_values.append(stage)
            if stage == LeadStage.WON.value:
                lead_fields.append("won_at = COALESCE(won_at, now())")
            elif stage == LeadStage.COLD_LEAD.value:
                lead_fields.append("cold_lead_at = COALESCE(cold_lead_at, now())")

        if source is not UNSET:
            if source is None:
                lead_fields.append("source = NULL")
            else:
                await get_source_service().assert_usable(str(source))
                lead_fields.append("source = %s")
                lead_values.append(source)

        if priority is not None:
            lead_fields.append("priority = %s::lead_priority")
            lead_values.append(priority.value)

        if open_status is not None:
            lead_fields.append("open_status = %s::lead_open_status")
            lead_values.append(open_status.value)
            if open_status is LeadOpenStatus.INACTIVE:
                lead_fields.append("closed_at = COALESCE(closed_at, now())")
            else:
                # Reopening clears the milestone: an open lead is not closed.
                lead_fields.append("closed_at = NULL")

        if owner is not UNSET:
            if owner is not None:
                await self._assert_assignable(UUID(str(owner)), field="owner")
                lead_values.append(str(owner))
            else:
                lead_values.append(None)
            lead_fields.append("owner = %s")

        if followers is not UNSET:
            follower_ids = self._parse_user_ids(followers, field="followers")
            if follower_ids:
                await self._assert_assignable_many(follower_ids)
            lead_values.append(follower_ids)
            lead_fields.append("followers = %s")

        if tags is not UNSET:
            lead_values.append(self._clean_tags(tags))
            lead_fields.append("tags = %s")

        if followup_date is not UNSET:
            lead_values.append(followup_date)
            lead_fields.append("followup_date = %s")

        # ------------------------------------------------------ lead record
        for column, value in (
            ("role", role),
            ("business_name", business_name),
            ("street_address", street_address),
            ("city", city),
            ("postal_code", postal_code),
            ("website", website),
        ):
            if value is not UNSET:
                lead_fields.append(f"{column} = %s")
                lead_values.append(_clean_optional_text(value))

        # ------------------------------------------------- enquiry corrections
        if first_name is not UNSET:
            submission_fields.append("first_name = %s")
            submission_values.append(
                _required_text(first_name, field="first_name", label="First name")
            )

        if last_name is not UNSET:
            submission_fields.append("last_name = %s")
            submission_values.append(
                _required_text(last_name, field="last_name", label="Last name")
            )

        if email is not UNSET:
            address = (email or "").strip().lower()
            check = DataValidator.validate_email_address(address)
            if not address or not check.is_valid:
                raise ValidationException(
                    "Please enter a valid email address",
                    error_code=ErrorCode.INVALID_FORMAT,
                    field="email",
                    details={"reasons": check.errors},
                )
            submission_fields.append("email = %s")
            submission_values.append(address)

        if telephone is not UNSET:
            typed = (telephone or "").strip()
            if typed:
                submission_fields.extend(["telephone = %s", "telephone_raw = %s"])
                submission_values.extend([_normalise_phone(typed), typed])
            else:
                submission_fields.extend(["telephone = NULL", "telephone_raw = NULL"])

        if message is not UNSET:
            submission_fields.append("message = %s")
            submission_values.append(_clean_optional_text(message))

        if sector is not UNSET:
            submission_fields.append("sector = %s")
            submission_values.append(_clean_sector(sector) if sector else None)

        if services is not UNSET:
            submission_fields.append("services = %s")
            submission_values.append(_clean_services(services))

        if page_url is not UNSET:
            submission_fields.append("page_url = %s")
            submission_values.append(_clean_optional_text(page_url))

        if referrer is not UNSET:
            submission_fields.append("referrer = %s")
            submission_values.append(_clean_optional_text(referrer))

        # -------------------------------------------------- shared attribution
        if form_key is not UNSET:
            key = (form_key or "").strip()
            if key not in FORM_KEYS:
                raise ValidationException(
                    "Unknown form",
                    error_code=ErrorCode.INVALID_VALUE,
                    field="form_key",
                    details={"allowed": sorted(FORM_KEYS)},
                )
            lead_fields.append("form_key = %s")
            lead_values.append(key)
            submission_fields.append("form_key = %s")
            submission_values.append(key)

        if source_page is not UNSET:
            page = (source_page or "").strip()
            if not page.startswith("/"):
                raise ValidationException(
                    "source_page must be a site path",
                    error_code=ErrorCode.INVALID_FORMAT,
                    field="source_page",
                )
            lead_fields.append("source_page = %s")
            lead_values.append(page)
            submission_fields.append("source_page = %s")
            submission_values.append(page)

        if not lead_fields and not submission_fields:
            return await self.get_lead(lead_id)

        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    # Whether this edit is an *assignment* depends on what the
                    # row pointed at before the update, so it is read first.
                    previous_owner: Optional[str] = None
                    if owner is not UNSET:
                        await cur.execute(
                            "SELECT owner FROM leads WHERE id = %s", (lead_id,)
                        )
                        prior = await cur.fetchone()
                        if prior and prior["owner"]:
                            previous_owner = str(prior["owner"])

                    # When staff did not touch the city, fill an empty one from
                    # the visitor's geo answer. Machine data seeds a blank field
                    # only; it never overwrites a typed correction (or a value
                    # staff deliberately cleared, which arrives as ``None``).
                    if city is UNSET:
                        await cur.execute(
                            """
                            SELECT NULLIF(btrim(l.city), '') AS city,
                                   NULLIF(btrim(fs.client_city), '') AS client_city
                            FROM leads l
                            JOIN form_submissions fs ON fs.id = l.submission_id
                            WHERE l.id = %s
                            """,
                            (lead_id,),
                        )
                        geo = await cur.fetchone()
                        if geo and not geo["city"] and geo["client_city"]:
                            lead_fields.append("city = %s")
                            lead_values.append(geo["client_city"])

                    if submission_fields:
                        await cur.execute(
                            f"""
                            UPDATE form_submissions AS fs
                            SET {', '.join(submission_fields)}
                            FROM leads AS l
                            WHERE l.submission_id = fs.id AND l.id = %s
                            """,
                            tuple(submission_values) + (lead_id,),
                        )

                    if lead_fields:
                        await cur.execute(
                            f"""
                            UPDATE leads
                            SET {', '.join(lead_fields)}
                            WHERE id = %s
                            RETURNING {LEAD_PUBLIC_COLUMNS}
                            """,
                            tuple(lead_values) + (lead_id,),
                        )
                        row = await cur.fetchone()
                    else:
                        # Only the enquiry changed; read the lead back so the
                        # caller still receives the full record.
                        await cur.execute(
                            f"SELECT {LEAD_PUBLIC_COLUMNS} FROM leads WHERE id = %s",
                            (lead_id,),
                        )
                        row = await cur.fetchone()
                await conn.commit()
        except psycopg_errors.ForeignKeyViolation:
            raise BusinessLogicException(
                "Staff member not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
            )

        # The dashboard's follow-up queue and the leads list are cached; a
        # moved date, a changed status or an edited contact detail must not
        # wait for the TTL.
        if lead_fields or submission_fields:
            await invalidate_followup_queue()
            await invalidate_crm_lists()

        if not row:
            raise BusinessLogicException(
                "Lead not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
            )

        logger.info(
            "Lead updated: id=%s lead_fields=%s enquiry_fields=%s",
            lead_id,
            ", ".join(lead_fields) or "-",
            ", ".join(submission_fields) or "-",
        )

        # Realtime fan-out, after the commit: every reader's open table
        # refetches, and a genuinely new owner also gets a bell entry.
        changed = [field.split(" = ")[0] for field in lead_fields]
        if submission_fields:
            changed.append("enquiry")
        await publish_lead_changed(lead_id, changes=changed, actor_id=actor_id)

        current_owner = str(row["owner"]) if row.get("owner") else None
        if owner is not UNSET and current_owner and current_owner != previous_owner:
            await notify_lead_assigned(
                lead_id, owner_id=current_owner, actor_id=actor_id
            )

        return serialize_lead(row)

    async def delete_lead(
        self, lead_id: str, *, actor_id: Optional[str] = None
    ) -> None:
        """Delete a lead together with the submission it came from.

        The submission row is removed too, so no orphaned enquiry or
        attribution survives a deleted lead. Linked bookings, answers and
        visitor links follow their own cascade rules.
        """
        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT submission_id FROM leads WHERE id = %s", (lead_id,)
                    )
                    row = await cur.fetchone()
                    if not row:
                        raise BusinessLogicException(
                            "Lead not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
                        )
                    await cur.execute("DELETE FROM leads WHERE id = %s", (lead_id,))
                    await cur.execute(
                        "DELETE FROM form_submissions WHERE id = %s",
                        (row["submission_id"],),
                    )
                await conn.commit()
        except psycopg_errors.ForeignKeyViolation:
            raise BusinessLogicException(
                "Lead could not be deleted; related records are still in use",
                error_code=ErrorCode.OPERATION_NOT_ALLOWED,
            )

        await invalidate_followup_queue()
        await invalidate_crm_lists()
        # Reuse the lead-changed event so every open table refetches; the
        # "deleted" change tells listeners the row is gone rather than edited.
        await publish_lead_changed(lead_id, changes=["deleted"], actor_id=actor_id)
        logger.info(
            "Lead deleted: id=%s submission=%s", lead_id, row["submission_id"]
        )

    @staticmethod
    def _parse_user_ids(values: Any, *, field: str) -> List[UUID]:
        """De-duplicate staff ids, rejecting anything that is not a UUID."""
        parsed: List[UUID] = []
        for item in values or []:
            try:
                user_id = item if isinstance(item, UUID) else UUID(str(item))
            except (ValueError, AttributeError):
                raise ValidationException(
                    f"{field} contains an invalid user id",
                    error_code=ErrorCode.INVALID_FORMAT,
                    field=field,
                )
            if user_id not in parsed:
                parsed.append(user_id)
        return parsed

    @staticmethod
    def _clean_tags(values: Any) -> List[str]:
        """Trim, de-duplicate and cap the free-form labels."""
        cleaned: List[str] = []
        for item in values or []:
            tag = str(item).strip()
            if not tag:
                continue
            if len(tag) > _TAG_MAX_LEN:
                raise ValidationException(
                    f"A tag may be at most {_TAG_MAX_LEN} characters",
                    error_code=ErrorCode.INVALID_VALUE,
                    field="tags",
                )
            if tag not in cleaned:
                cleaned.append(tag)
        if len(cleaned) > MAX_TAGS:
            raise ValidationException(
                f"At most {MAX_TAGS} tags per lead",
                error_code=ErrorCode.INVALID_VALUE,
                field="tags",
            )
        return cleaned

    @staticmethod
    async def _assert_assignable(user_id: UUID, *, field: str) -> None:
        """Refuse to assign a lead to a missing or deactivated account.

        The foreign key alone would accept a deactivated user, which would
        leave the lead invisible to whoever is actually on duty.
        """
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT status FROM users WHERE id = %s", (str(user_id),)
                )
                row = await cur.fetchone()

        if not row:
            raise BusinessLogicException(
                "Staff member not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
            )
        if str(row["status"]) != UserStatus.ACTIVE.value:
            raise ValidationException(
                "That account is deactivated",
                error_code=ErrorCode.INVALID_VALUE,
                field=field,
            )

    @staticmethod
    async def _assert_assignable_many(user_ids: Sequence[UUID]) -> None:
        """Check a whole follower set in one query.

        A bad id would otherwise surface as a foreign-key error (HTTP 500)
        instead of a validation message on the field that caused it.
        """
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id, status FROM users WHERE id = ANY(%s)",
                    ([str(user_id) for user_id in user_ids],),
                )
                rows = await cur.fetchall()

        active = {
            str(row["id"])
            for row in rows
            if str(row["status"]) == UserStatus.ACTIVE.value
        }
        missing = [str(user_id) for user_id in user_ids if str(user_id) not in active]
        if missing:
            raise ValidationException(
                "Some followers are missing or deactivated",
                error_code=ErrorCode.INVALID_VALUE,
                field="followers",
                details={"user_ids": missing},
            )


_submission_service: Optional[SubmissionService] = None


def get_submission_service() -> SubmissionService:
    """Return the process-wide form service."""
    global _submission_service
    if _submission_service is None:
        _submission_service = SubmissionService()
    return _submission_service

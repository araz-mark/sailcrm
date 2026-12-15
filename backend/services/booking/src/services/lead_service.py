"""Who is this? Resolving a booking to the lead we already hold.

A visitor who booked a call after filling in the contact form is one person, not
two, so the confirm step reuses the lead it can find before it creates anything
(BookCallStrategy.md §6.2). The rule is deliberately narrow:

* **Lookup** matches the normalised phone or the lower-cased email of a previous
  submission, newest first, ignoring spam-labelled ones. Either key is enough:
  people mistype one of the two, and a duplicate lead is worse than a missed
  merge because staff have to reconcile it by hand.
* **Reuse** never steps on staff work. Only an empty ``role``, an empty
  ``business_name``, an empty ``city``, the tag list, the priority (and only
  while the lead is still in its opening stage) and the stage are touched: a
  booking *is* a booked meeting, so the lead moves to the stage staff named for
  it — except out of a settled stage (won/lost/cold), because a client who
  already signed is not re-opened by booking another call. ``owner``, ``source``
  and ``followers`` belong to whoever is working the lead.
* **Create** writes the submission first, then its lead, in the same
  transaction — the same order intake uses, because ``leads.submission_id`` is
  NOT NULL and unique. The submission carries the draft as ``payload`` and the
  page context (source page, page URL, referrer) the wizard captured, so the
  booking has the same evidence trail and the same tracking an enquiry has.
  The lead is filed under the online-meeting source, and the captured page's
  origin becomes ``leads.website``.

``form_key`` is ``booking_request``: a value the browser cannot post (see
``FORM_KEYS``), so a submission written here is always a confirmed appointment
and never a form someone crafted.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb

from backend.libs.common.logging import get_logger
from backend.libs.contracts.models.form_submission import FORM_KEYS
from backend.libs.contracts.models.lead import LeadPriority, LeadStage
from backend.libs.integrations.geoip import GeoLocation
from backend.services.booking.src.domain import qualification as qualification_rules
from backend.services.booking.src.domain.refs import Profession
from backend.services.forms.src.services.attribution_service import resolve_lead_source_slug

logger = get_logger(__name__)

BOOKING_FORM_KEY = "booking_request"

# Written by the Calendly sync when a meeting was booked directly in Calendly
# and has no website draft behind it (0016_calendly_sync).
CALENDLY_FORM_KEY = "calendly_meeting"

# The stage a confirmed appointment files its lead under. Staff own the
# pipeline, so this is a preference: ``StageService.resolve_stage`` answers with
# whatever stage can still take a lead when the row was renamed or deleted.
MEETING_BOOKED_STAGE = "meeting_booked"

# Every booking carries this tag, whichever questionnaire rules fired, so staff
# can filter "booked a call" without knowing which signals applied.
MEETING_BOOKED_TAG = f"{qualification_rules.TAG_PREFIX}meeting_booked"

# The source a website booking is filed under (seeded by ``0011``). Enquiries
# only ever point at a slug the catalogue owns; a booking behaves the same, so
# a retired source leaves the lead unclassified instead of broken.
ONLINE_MEETING_SOURCE = "website_online_meeting"

# The source a Calendly-imported meeting is filed under (seeded by ``0016``).
CALENDLY_MEETING_SOURCE = "calendly_meeting"

# Stages a booking must not pull a lead out of: a signed client is not back to
# "meeting booked" because they booked another call.
_SETTLED_STAGES = [LeadStage.WON.value, LeadStage.LOST.value, LeadStage.COLD_LEAD.value]

# Where a booking is presented as having come from. The wizard lives on every
# page, so the path the visitor was on is stored on the draft and copied here;
# this is the fallback when the client did not send one.
DEFAULT_SOURCE_PAGE = "/book-a-call/"

# Mirrors the cap the intake service applies to hand-typed tags.
MAX_TAGS = 20

# Questionnaire answers that name the practice. First non-empty wins, because
# the medical sections ask for the practice and the company sections ask for the
# company: they are the same field to a CRM.
_BUSINESS_NAME_QUESTIONS = ("practice_name", "business_name", "company_name")

if BOOKING_FORM_KEY not in FORM_KEYS or CALENDLY_FORM_KEY not in FORM_KEYS:  # pragma: no cover
    raise RuntimeError("form_submissions.FORM_KEYS must allow the booking form keys")


def business_name_from(answers: Mapping[str, Any]) -> Optional[str]:
    """The practice/company name an answer supplies, clipped for the column."""
    for question_id in _BUSINESS_NAME_QUESTIONS:
        value = (answers or {}).get(question_id)
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    return None


def _merge_tags(existing: Sequence[str], addition: Sequence[str]) -> List[str]:
    merged: List[str] = []
    for tag in list(existing or []) + list(addition or []):
        candidate = (tag or "").strip()
        if candidate and candidate not in merged:
            merged.append(candidate)
    return merged[:MAX_TAGS]


def _tracking(draft: Mapping[str, Any]) -> Dict[str, Optional[str]]:
    """The page context the wizard captured, bounded to what the columns hold.

    A draft saved by the previous wizard carries no ``page_url``; the source
    page stands in so the Tracking panel is never half-empty for an old tab.
    """
    source_page = (draft.get("source_page") or DEFAULT_SOURCE_PAGE)[:255]
    page_url = (draft.get("page_url") or source_page)[:2000]
    referrer = (draft.get("referrer") or "").strip()[:2000] or None
    return {"source_page": source_page, "page_url": page_url, "referrer": referrer}


def site_of(url: Optional[str]) -> Optional[str]:
    """``https://www.example.co.uk/page?x=1`` -> ``https://www.example.co.uk``."""
    parsed = urlsplit(url or "")
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc}"[:255]


def _snapshot(
    draft: Mapping[str, Any],
    profession: Profession,
    answers: Mapping[str, Any],
) -> Dict[str, Any]:
    """The evidence stored on ``form_submissions.payload``.

    Verbatim answers, the chosen slot and the wizard's context: enough to
    reconstruct what was booked without joining anything.
    """
    slot = draft.get("slot_start")
    return {
        "draft_id": str(draft.get("id")),
        "profession": profession.id,
        "profession_label": profession.label,
        "sector": profession.sector,
        "method": draft.get("meeting_method"),
        "slot_start": slot.astimezone(timezone.utc).isoformat() if isinstance(slot, datetime) else slot,
        "invitee_timezone": draft.get("invitee_timezone"),
        "answers": dict(answers or {}),
        "quote_reference": draft.get("quote_reference"),
        "source_page": draft.get("source_page"),
        "page_url": draft.get("page_url"),
        "referrer": draft.get("referrer"),
    }


async def resolve_or_create(
    cur: Any,
    *,
    draft: Mapping[str, Any],
    profession: Profession,
    answers: Mapping[str, Any],
    qualification: Mapping[str, Any],
    stage: str,
    idempotency_key: str,
    client_ip_hash: Optional[str] = None,
    user_agent: Optional[str] = None,
    client_location: Optional[GeoLocation] = None,
) -> Dict[str, Any]:
    """Return the lead for this booking, creating the enquiry if it is new.

    ``cur`` is the caller's cursor, so the lookup, the updates and the inserts
    share the confirm transaction. ``stage`` is resolved by the caller because
    ``StageService`` reads on its own connection and must not be called while
    this transaction holds a row lock.

    ``client_location`` is the best-effort city resolved from the booking
    request's address (see ``libs/integrations/geoip``): it seeds an empty
    ``leads.city`` and is stored on the new submission beside the rest of the
    machine context. ``None`` is a normal outcome and changes nothing.
    """
    email = (draft.get("email") or "").strip().lower()
    telephone = (draft.get("telephone") or "").strip()
    tags = _merge_tags([MEETING_BOOKED_TAG], qualification_rules.lead_tags(qualification))
    priority = str(qualification.get("priority") or LeadPriority.MEDIUM.value)
    business_name = business_name_from(answers)
    tracking = _tracking(draft)
    source_page = tracking["source_page"]
    geo_city = client_location.city if client_location else None

    if email or telephone:
        predicates = []
        params: List[Any] = []
        if email:
            predicates.append("lower(fs.email) = %s")
            params.append(email)
        if telephone:
            predicates.append("fs.telephone = %s")
            params.append(telephone)
        params.append(LeadStage.SPAM.value)

        await cur.execute(
            f"""
            SELECT fs.id AS submission_id, l.id AS lead_id, l.stage, l.priority,
                   l.role, l.business_name, l.city, l.tags, fs.client_city
            FROM form_submissions fs
            JOIN leads l ON l.submission_id = fs.id
            WHERE ({" OR ".join(predicates)}) AND l.stage <> %s
            ORDER BY fs.created_at DESC
            LIMIT 1
            """,
            params,
        )
        existing = await cur.fetchone()

        if existing is not None:
            new_tags = _merge_tags(existing["tags"], [MEETING_BOOKED_TAG, *tags])
            # The booking's own address answer fills an empty city, falling back
            # to the original enquiry's resolved city; a city already typed by
            # staff (or seeded earlier) is left alone.
            city = geo_city or ((existing.get("client_city") or "").strip() or None)
            # Only a lead nobody has worked yet may be re-prioritised: once staff
            # have moved it, their judgement outranks our rule table.
            upgrade = existing["stage"] == LeadStage.NEW.value and qualification_rules.outranks(
                str(existing["priority"]), priority
            )
            await cur.execute(
                """
                UPDATE leads SET
                    role = COALESCE(role, %s),
                    business_name = COALESCE(business_name, %s),
                    city = COALESCE(NULLIF(btrim(city), ''), %s),
                    tags = %s,
                    stage = CASE WHEN stage = ANY(%s::text[]) THEN stage ELSE %s END,
                    priority = CASE WHEN %s THEN %s::lead_priority ELSE priority END,
                    updated_at = now()
                WHERE id = %s
                """,
                (
                    profession.role,
                    business_name,
                    city,
                    new_tags,
                    _SETTLED_STAGES,
                    stage,
                    upgrade,
                    priority,
                    existing["lead_id"],
                ),
            )
            logger.info(
                "booking.lead_reused: lead=%s submission=%s stage=%s tags=%s upgraded=%s",
                existing["lead_id"],
                existing["submission_id"],
                existing["stage"],
                new_tags,
                upgrade,
            )
            return {
                "lead_id": str(existing["lead_id"]),
                "submission_id": str(existing["submission_id"]),
                "created": False,
            }

    snapshot = _snapshot(draft, profession, answers)
    # The source is a catalogue row like any other: the booking names the one it
    # wants, and is left unclassified when staff retired it.
    source = await resolve_lead_source_slug(cur, ONLINE_MEETING_SOURCE)
    await cur.execute(
        """
        INSERT INTO form_submissions
            (form_key, source_page, page_url, referrer, first_name, last_name, email,
             telephone, telephone_raw, sector, message, services, extra, payload,
             honeypot_filled, client_ip_hash, user_agent, idempotency_key,
             client_city, client_region, client_country_code, client_geo_source)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, '{}', '{}', %s,
                false, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            BOOKING_FORM_KEY,
            source_page,
            tracking["page_url"],
            tracking["referrer"],
            draft.get("first_name") or "",
            draft.get("last_name") or "",
            draft.get("email") or "",
            draft.get("telephone"),
            draft.get("telephone_raw"),
            profession.sector,
            Jsonb(snapshot),
            client_ip_hash,
            (user_agent or "")[:400] or None,
            idempotency_key,
            geo_city,
            client_location.region if client_location else None,
            client_location.country_code if client_location else None,
            client_location.source if client_location else None,
        ),
    )
    submission = await cur.fetchone()

    await cur.execute(
        """
        INSERT INTO leads
            (submission_id, stage, form_key, source_page, role, priority, tags,
             source, website, city)
        VALUES (%s, %s, %s, %s, %s, %s::lead_priority, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            submission["id"],
            stage,
            BOOKING_FORM_KEY,
            source_page,
            profession.role,
            priority,
            tags,
            source,
            site_of(tracking["page_url"]),
            geo_city,
        ),
    )
    lead = await cur.fetchone()

    logger.info(
        "booking.lead_created: lead=%s submission=%s profession=%s sector=%s priority=%s source=%s",
        lead["id"],
        submission["id"],
        profession.id,
        profession.sector,
        priority,
        source,
    )
    return {
        "lead_id": str(lead["id"]),
        "submission_id": str(submission["id"]),
        "created": True,
    }


def _imported_snapshot(
    *,
    invitee: Mapping[str, Any],
    event: Mapping[str, Any],
    meeting_method: str,
    start_utc: datetime,
    end_utc: datetime,
    invitee_timezone: str,
    source_page: str,
) -> Dict[str, Any]:
    """The evidence stored on a Calendly-imported submission.

    There is no website draft behind a direct Calendly booking, so the snapshot
    records the Calendly handles and the chosen slot instead of a draft id.
    """
    return {
        "source": "calendly_sync",
        "invitee_uri": invitee.get("uri"),
        "event_uri": event.get("uri") or invitee.get("event"),
        "method": meeting_method,
        "slot_start": (
            start_utc.astimezone(timezone.utc).isoformat()
            if isinstance(start_utc, datetime)
            else start_utc
        ),
        "slot_end": (
            end_utc.astimezone(timezone.utc).isoformat()
            if isinstance(end_utc, datetime)
            else end_utc
        ),
        "invitee_timezone": invitee_timezone,
        "answers": {},
        "source_page": source_page,
    }


async def resolve_or_create_imported(
    cur: Any,
    *,
    email: str,
    first_name: str,
    last_name: str,
    telephone: Optional[str],
    stage: str,
    idempotency_key: str,
    invitee: Mapping[str, Any],
    event: Mapping[str, Any],
    meeting_method: str,
    start_utc: datetime,
    end_utc: datetime,
    invitee_timezone: str,
    source_page: str = DEFAULT_SOURCE_PAGE,
) -> Dict[str, Any]:
    """Return the lead for a Calendly-imported meeting, creating it if new.

    The lookup and reuse rules are the same as :func:`resolve_or_create`, minus
    the profession/business facts only a website draft carries: an imported
    invitee tells us who they are and when they booked. A new lead is filed
    under ``calendly_meeting`` so staff can tell a direct Calendly booking from
    one the wizard created.
    """
    email = (email or "").strip().lower()
    telephone = (telephone or "").strip() or None
    tags = [MEETING_BOOKED_TAG]
    priority = LeadPriority.MEDIUM.value
    page = (source_page or DEFAULT_SOURCE_PAGE)[:255]

    if email or telephone:
        predicates = []
        params: List[Any] = []
        if email:
            predicates.append("lower(fs.email) = %s")
            params.append(email)
        if telephone:
            predicates.append("fs.telephone = %s")
            params.append(telephone)
        params.append(LeadStage.SPAM.value)

        await cur.execute(
            f"""
            SELECT fs.id AS submission_id, l.id AS lead_id, l.stage, l.tags
            FROM form_submissions fs
            JOIN leads l ON l.submission_id = fs.id
            WHERE ({" OR ".join(predicates)}) AND l.stage <> %s
            ORDER BY fs.created_at DESC
            LIMIT 1
            """,
            params,
        )
        existing = await cur.fetchone()
        if existing is not None:
            new_tags = _merge_tags(existing["tags"], tags)
            await cur.execute(
                """
                UPDATE leads SET
                    tags = %s,
                    stage = CASE WHEN stage = ANY(%s::text[]) THEN stage ELSE %s END,
                    updated_at = now()
                WHERE id = %s
                """,
                (new_tags, _SETTLED_STAGES, stage, existing["lead_id"]),
            )
            logger.info(
                "calendly.lead_reused: lead=%s submission=%s stage=%s tags=%s",
                existing["lead_id"],
                existing["submission_id"],
                existing["stage"],
                new_tags,
            )
            return {
                "lead_id": str(existing["lead_id"]),
                "submission_id": str(existing["submission_id"]),
                "created": False,
            }

    snapshot = _imported_snapshot(
        invitee=invitee,
        event=event,
        meeting_method=meeting_method,
        start_utc=start_utc,
        end_utc=end_utc,
        invitee_timezone=invitee_timezone,
        source_page=page,
    )
    source = await resolve_lead_source_slug(cur, CALENDLY_MEETING_SOURCE)
    await cur.execute(
        """
        INSERT INTO form_submissions
            (form_key, source_page, page_url, referrer, first_name, last_name, email,
             telephone, telephone_raw, sector, message, services, extra, payload,
             honeypot_filled, idempotency_key)
        VALUES (%s, %s, NULL, NULL, %s, %s, %s, %s, NULL, NULL, NULL, '{}', '{}',
                %s, false, %s)
        RETURNING id
        """,
        (
            CALENDLY_FORM_KEY,
            page,
            (first_name or "")[:100],
            (last_name or "")[:100],
            email,
            telephone,
            Jsonb(snapshot),
            idempotency_key,
        ),
    )
    submission = await cur.fetchone()

    await cur.execute(
        """
        INSERT INTO leads
            (submission_id, stage, form_key, source_page, priority, tags, source)
        VALUES (%s, %s, %s, %s, %s::lead_priority, %s, %s)
        RETURNING id
        """,
        (
            submission["id"],
            stage,
            CALENDLY_FORM_KEY,
            page,
            priority,
            tags,
            source,
        ),
    )
    lead = await cur.fetchone()

    logger.info(
        "calendly.lead_created: lead=%s submission=%s priority=%s source=%s",
        lead["id"],
        submission["id"],
        priority,
        source,
    )
    return {
        "lead_id": str(lead["id"]),
        "submission_id": str(submission["id"]),
        "created": True,
    }


__all__ = [
    "BOOKING_FORM_KEY",
    "CALENDLY_FORM_KEY",
    "CALENDLY_MEETING_SOURCE",
    "DEFAULT_SOURCE_PAGE",
    "MEETING_BOOKED_STAGE",
    "MEETING_BOOKED_TAG",
    "ONLINE_MEETING_SOURCE",
    "business_name_from",
    "resolve_or_create",
    "resolve_or_create_imported",
    "site_of",
]

"""A booked call attaches to the person, not to a second lead.

``resolve_or_create`` runs inside the confirm transaction and is the whole of the
"one prospect, one lead" rule (§6.2). The cursor is faked rather than mocked with
expectations: these tests assert on the SQL that is issued, because what matters
is that a reused lead is *not* touched where staff own it, and that a new one
writes exactly one submission and one lead.
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from backend.libs.integrations.geoip import GeoLocation
from backend.services.booking.src.domain import refs
from backend.services.booking.src.services.lead_service import (
    BOOKING_FORM_KEY,
    MEETING_BOOKED_STAGE,
    MEETING_BOOKED_TAG,
    ONLINE_MEETING_SOURCE,
    resolve_or_create,
)

pytestmark = pytest.mark.asyncio

PROFESSION = refs.profession("salaried-gp")

DRAFT = {
    "id": uuid4(),
    "profession": PROFESSION.id,
    "meeting_method": "zoom",
    "slot_start": datetime(2026, 12, 15, 14, 30, tzinfo=timezone.utc),
    "invitee_timezone": "Europe/London",
    "first_name": "Alex",
    "last_name": "Shepherd",
    "email": "Alex@Example.com",
    "telephone": "+447700900123",
    "telephone_raw": "07700 900123",
    "source_page": "/salaried-gps/",
    "page_url": "https://www.sial-accountants.co.uk/salaried-gps/?utm_source=google",
    "referrer": "https://www.google.com/",
    "quote_reference": None,
    "expires_at": datetime.now(timezone.utc) + timedelta(days=7),
}

QUALIFICATION = {"priority": "high", "tags": ["ready_to_proceed"]}


class FakeCursor:
    """Answers each statement with the row the following ``fetchone`` expects."""

    def __init__(self, existing=None, source=ONLINE_MEETING_SOURCE) -> None:
        self.existing = existing
        self.source = source
        self.queries = []
        self.submission_id = uuid4()
        self.lead_id = uuid4()
        self._next = None

    async def execute(self, sql, params=None) -> None:
        self.queries.append((" ".join(str(sql).split()), params))
        if "JOIN leads l ON l.submission_id" in sql:
            self._next = self.existing
        elif "FROM lead_sources" in sql:
            self._next = {"slug": self.source} if self.source else None
        elif "INSERT INTO form_submissions" in sql:
            self._next = {"id": self.submission_id}
        elif "INSERT INTO leads" in sql:
            self._next = {"id": self.lead_id}
        else:
            self._next = None

    async def fetchone(self):
        return self._next

    # -- helpers -----------------------------------------------------------
    def find(self, fragment: str):
        for sql, params in self.queries:
            if fragment in sql:
                return sql, params
        raise AssertionError(f"no statement containing {fragment!r}: {[q[0] for q in self.queries]}")


def _call(cur, **overrides):
    arguments = {
        "draft": DRAFT,
        "profession": PROFESSION,
        "answers": {"services_required": ["type2-forms"]},
        "qualification": QUALIFICATION,
        "stage": MEETING_BOOKED_STAGE,
        "idempotency_key": "draft:abc",
    }
    arguments.update(overrides)
    return resolve_or_create(cur, **arguments)


async def test_an_email_match_reuses_the_lead() -> None:
    existing = {
        "submission_id": uuid4(),
        "lead_id": uuid4(),
        "stage": "new",
        "priority": "low",
        "role": None,
        "business_name": None,
        "tags": [],
    }
    cur = FakeCursor(existing=existing)

    result = await _call(cur)

    assert result == {
        "lead_id": str(existing["lead_id"]),
        "submission_id": str(existing["submission_id"]),
        "created": False,
    }
    # Nothing new was written: only the lead was touched.
    assert not any("INSERT INTO" in sql for sql, _ in cur.queries)


async def test_the_lookup_matches_a_lower_cased_email_and_excludes_spam() -> None:
    cur = FakeCursor()

    await _call(cur)

    sql, params = cur.find("JOIN leads l ON l.submission_id")
    assert "lower(fs.email) = %s" in sql
    assert "l.stage <> %s" in sql
    assert "spam" in params
    assert "alex@example.com" in params


async def test_the_lookup_still_finds_a_person_by_phone_alone() -> None:
    cur = FakeCursor()
    draft = {**DRAFT, "email": None}

    await _call(cur, draft=draft)

    sql, params = cur.find("JOIN leads l ON l.submission_id")
    assert "fs.telephone = %s" in sql
    assert "lower(fs.email)" not in sql
    assert "+447700900123" in params


async def test_a_reused_lead_moves_to_meeting_booked_but_keeps_its_source() -> None:
    existing = {
        "submission_id": uuid4(),
        "lead_id": uuid4(),
        "stage": "contacted",
        "priority": "low",
        "role": "GP Partner",
        "business_name": "Riverside Surgery",
        "tags": ["booking:ready_to_proceed"],
    }
    cur = FakeCursor(existing=existing)

    await _call(cur)

    sql, params = cur.find("UPDATE leads SET")
    # Only the empty columns are filled, and a worked lead keeps its priority.
    assert "role = COALESCE(role, %s)" in sql
    assert "business_name = COALESCE(business_name, %s)" in sql
    # The appointment is a booked meeting, so the stage moves — unless the lead
    # already closed, which no booking should silently re-open.
    assert "stage = CASE WHEN stage = ANY(%s::text[]) THEN stage ELSE %s END" in sql
    settled = next(item for item in params if isinstance(item, list) and "cold_lead" in item)
    assert "won" in settled
    assert MEETING_BOOKED_STAGE in params
    # Who owns the lead is still staff's call.
    assert "owner" not in sql
    assert "source = " not in sql
    assert False in params  # the priority CASE stayed closed


async def test_an_unworked_lead_may_be_re_prioritised() -> None:
    existing = {
        "submission_id": uuid4(),
        "lead_id": uuid4(),
        "stage": "new",
        "priority": "low",
        "role": None,
        "business_name": None,
        "tags": [],
    }
    cur = FakeCursor(existing=existing)

    await _call(cur)

    _, params = cur.find("UPDATE leads SET")
    assert True in params
    assert "high" in params


async def test_tags_are_merged_without_duplicates() -> None:
    existing = {
        "submission_id": uuid4(),
        "lead_id": uuid4(),
        "stage": "new",
        "priority": "high",
        "role": None,
        "business_name": None,
        "tags": ["booking:ready_to_proceed", "vip"],
    }
    cur = FakeCursor(existing=existing)

    await _call(cur)

    _, params = cur.find("UPDATE leads SET")
    merged = next(
        item
        for item in params
        if isinstance(item, list) and any(str(tag).startswith("booking:") for tag in item)
    )
    # The meeting tag is always added, and the stored tags keep their order.
    assert merged == ["booking:ready_to_proceed", "vip", MEETING_BOOKED_TAG]


async def test_no_match_creates_one_submission_and_one_lead() -> None:
    cur = FakeCursor()

    result = await _call(cur)

    assert result["created"] is True
    assert sql_count(cur, "INSERT INTO form_submissions") == 1
    assert sql_count(cur, "INSERT INTO leads") == 1

    _, submission = cur.find("INSERT INTO form_submissions")
    assert submission[0] == BOOKING_FORM_KEY
    assert submission[1] == "/salaried-gps/"
    # The page context the wizard captured, not a copy of the path.
    assert submission[2] == DRAFT["page_url"]
    assert submission[3] == DRAFT["referrer"]
    assert submission[6] == "Alex@Example.com"  # the address as given
    assert submission[9] == PROFESSION.sector

    _, lead = cur.find("INSERT INTO leads")
    assert lead[1] == MEETING_BOOKED_STAGE
    assert lead[2] == BOOKING_FORM_KEY
    assert lead[4] == PROFESSION.role
    assert lead[5] == "high"
    assert lead[6][0] == MEETING_BOOKED_TAG
    assert lead[7] == ONLINE_MEETING_SOURCE
    # The site the booking came through, so the Tracking panel is not blank.
    assert lead[8] == "https://www.sial-accountants.co.uk"


async def test_a_booking_with_no_source_page_is_filed_under_book_a_call() -> None:
    cur = FakeCursor()

    await _call(cur, draft={**DRAFT, "source_page": None, "page_url": None})

    _, submission = cur.find("INSERT INTO form_submissions")
    assert submission[1] == "/book-a-call/"
    # No page URL means no site to record: the lead is left without one rather
    # than pointed at the fallback path.
    _, lead = cur.find("INSERT INTO leads")
    assert lead[8] is None


async def test_a_retired_source_leaves_the_lead_unclassified() -> None:
    cur = FakeCursor(source=None)

    await _call(cur)

    _, lead = cur.find("INSERT INTO leads")
    assert lead[7] is None


async def test_the_practice_name_answer_becomes_the_business_name() -> None:
    existing = {
        "submission_id": uuid4(),
        "lead_id": uuid4(),
        "stage": "new",
        "priority": "high",
        "role": None,
        "business_name": None,
        "tags": [],
    }
    cur = FakeCursor(existing=existing)

    await _call(cur, answers={"practice_name": "Riverside Surgery"})

    _, params = cur.find("UPDATE leads SET")
    assert "Riverside Surgery" in params


async def test_a_new_lead_takes_its_city_from_the_resolved_location() -> None:
    cur = FakeCursor()
    location = GeoLocation(
        city="Manchester", region="England", country_code="GB", source="lookup"
    )

    await _call(cur, client_location=location)

    _, submission = cur.find("INSERT INTO form_submissions")
    assert tuple(submission[-4:]) == ("Manchester", "England", "GB", "lookup")
    _, lead = cur.find("INSERT INTO leads")
    assert lead[-1] == "Manchester"


async def test_a_reused_lead_fills_an_empty_city_without_overwriting_one() -> None:
    existing = {
        "submission_id": uuid4(),
        "lead_id": uuid4(),
        "stage": "new",
        "priority": "low",
        "role": None,
        "business_name": None,
        "city": None,
        "client_city": "Leeds",
        "tags": [],
    }
    cur = FakeCursor(existing=existing)

    await _call(cur, client_location=GeoLocation(city="Manchester"))

    sql, params = cur.find("UPDATE leads SET")
    assert "city = COALESCE(NULLIF(btrim(city), ''), %s)" in sql
    # The booking's own answer wins over the older enquiry's.
    assert "Manchester" in params
    assert "Leeds" not in params

    existing["client_city"] = "Leeds"
    cur = FakeCursor(existing=existing)
    await _call(cur)
    _, params = cur.find("UPDATE leads SET")
    assert "Leeds" in params


def sql_count(cur: FakeCursor, fragment: str) -> int:
    return sum(1 for sql, _ in cur.queries if fragment in sql)

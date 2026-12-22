"""The confirm flow, against stubs rather than Calendly and Postgres.

``BookingService.confirm`` is the one place the API writes to somebody else's
system, so its failure paths are the design: an already-booked draft replays, a
lost slot is a ``409`` the wizard can act on, a timeout is a ``502`` that leaves
the draft ``confirming`` for staff, and a rejected invitee hands the draft back
so the visitor may try again. Each of those is asserted here with the two
collaborators it depends on — the calendar and the draft row — replaced.
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from backend.libs.common.exceptions import (
    BusinessLogicException,
    ErrorCode,
    ValidationException,
)
from backend.libs.integrations.calendly.client import (
    CalendlyLocationKindError,
    CalendlyUnavailableError,
    CalendlyValidationError,
)
from backend.libs.security.recaptcha import RecaptchaVerdict
from backend.services.booking.src.domain.schemas import ConfirmRequest
from backend.services.booking.src.services import booking_service as booking_module
from backend.services.booking.src.services.booking_service import BookingService

pytestmark = pytest.mark.asyncio

SLOT = datetime(2026, 12, 15, 14, 30, tzinfo=timezone.utc)

DRAFT = {
    "id": uuid4(),
    "status": "draft",
    "profession": "salaried-gp",
    "meeting_method": "zoom",
    "slot_start": SLOT,
    "invitee_timezone": "Europe/London",
    "first_name": "Alex",
    "last_name": "Shepherd",
    "email": "alex@example.com",
    "telephone": "+447700900123",
    "telephone_raw": "07700 900123",
    "answers": {
        "current_accountant_status": ["yes-considering-change"],
        "marketing_source": ["google-website"],
        "services_required": ["type2-pension-forms"],
    },
    "quote_reference": None,
    "source_page": "/salaried-gps/",
    "expires_at": datetime.now(timezone.utc) + timedelta(days=7),
}

EXISTING = {
    "booking_ref": "SIAL-261215-K7QP2M",
    "status": "booked",
    "start_utc": SLOT,
    "end_utc": SLOT + timedelta(minutes=30),
    "invitee_timezone": "Europe/London",
    "meeting_method": "zoom",
    "join_url": "https://zoom.us/j/123",
    "cancel_url": "https://calendly.com/cancellations/1",
    "reschedule_url": "https://calendly.com/reschedulings/1",
    "lead_id": uuid4(),
}


class FakeCalendly:
    """Stands in for ``CalendlyClient``: records the invitee bodies it is sent."""

    def __init__(self, *, error=None, location_kind_error_first=False) -> None:
        self.calls = []
        self.error = error
        self.location_kind_error_first = location_kind_error_first
        self.event_calls = 0

    async def create_invitee(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        if self.location_kind_error_first and len(self.calls) == 1:
            raise CalendlyLocationKindError("location kind is not configured")
        return {
            "uri": "https://api.calendly.com/invitees/AAA",
            "event": "https://api.calendly.com/scheduled_events/BBB",
            "cancel_url": "https://calendly.com/cancellations/1",
            "reschedule_url": "https://calendly.com/reschedulings/1",
        }

    async def get_scheduled_event(self, event_uri):
        self.event_calls += 1
        return {
            "start_time": SLOT.isoformat().replace("+00:00", "Z"),
            "end_time": (SLOT + timedelta(minutes=45)).isoformat().replace("+00:00", "Z"),
            "location": {"join_url": "https://zoom.us/j/123"},
        }


class FakeStages:
    async def resolve_stage(self, preferred):
        return preferred


class StubBooking(BookingService):
    """``BookingService`` with the database and the diary replaced."""

    def __init__(self, *, draft=None, existing=None, free=True, verdict=None, calendar=None) -> None:
        self.draft = dict(DRAFT if draft is None else draft)
        self.existing = existing
        self.free = free
        self.verdict = verdict or RecaptchaVerdict(verified=True, score=0.9, reason="verified")
        self.calendar = calendar or FakeCalendly()
        self.marks = 0
        self.releases = 0
        self.invalidations = 0
        self.persisted = None
        self.recaptcha_tokens = []
        super().__init__(
            availability=self, calendar=self.calendar, verify_recaptcha=self._verify
        )

    # -- the diary ---------------------------------------------------------
    async def is_free(self, slot_start):
        return self.free

    def invalidate(self) -> None:
        self.invalidations += 1

    # -- the verifier ------------------------------------------------------
    async def _verify(self, token, *, client_ip=None):
        self.recaptcha_tokens.append(token)
        return self.verdict

    # -- the draft row -----------------------------------------------------
    async def _lock_draft(self, token):
        return self.draft

    async def _booking_for_draft(self, draft_id):
        return self.existing

    async def _mark_confirming(self, draft_id):
        self.marks += 1

    async def _release(self, draft_id):
        self.releases += 1

    async def _persist(self, **kwargs):
        self.persisted = kwargs
        return {
            "booking_ref": "SIAL-261215-K7QP2M",
            "status": "booked",
            "start_utc": kwargs["start_utc"],
            "end_utc": kwargs["end_utc"],
            "duration_minutes": 45,
            "timezone": "Europe/London",
            "method": kwargs["method"],
            "lead_id": str(uuid4()),
            "replay": False,
            "questions_skipped": kwargs["questions_skipped"],
        }


@pytest.fixture(autouse=True)
def _stub_stage_service(monkeypatch):
    monkeypatch.setattr(booking_module, "get_stage_service", lambda: FakeStages())


def _payload(**overrides) -> ConfirmRequest:
    body = {
        "token": "draft-token",
        "consent": True,
        "recaptcha_token": "recaptcha-token",
    }
    body.update(overrides)
    return ConfirmRequest(**body)


async def test_confirm_books_the_draft_and_reports_the_appointment() -> None:
    service = StubBooking()

    result = await service.confirm(_payload(), token="draft-token")

    assert result["booking_ref"] == "SIAL-261215-K7QP2M"
    assert result["duration_minutes"] == 45
    # The lock was taken, nothing was released, and the cached diary was dropped.
    assert (service.marks, service.releases, service.invalidations) == (1, 0, 1)
    assert service.recaptcha_tokens == ["recaptcha-token"]


async def test_the_invitee_carries_the_slot_contact_and_requested_room() -> None:
    service = StubBooking()

    await service.confirm(_payload(), token="draft-token")

    sent = service.calendar.calls[0]
    assert sent["start_time"] == "2026-12-15T14:30:00Z"
    assert sent["email"] == "alex@example.com"
    assert sent["name"] == "Alex Shepherd"
    assert sent["timezone_name"] == "Europe/London"
    assert sent["location"] == {"kind": "zoom_conference"}


async def test_an_already_booked_draft_replays_without_booking_again() -> None:
    service = StubBooking(draft={**DRAFT, "status": "booked"}, existing=EXISTING)

    result = await service.confirm(_payload(), token="draft-token")

    assert result["replay"] is True
    assert result["booking_ref"] == EXISTING["booking_ref"]
    assert service.calendar.calls == []
    assert service.marks == 0


async def test_a_lost_slot_answers_409_before_anything_is_booked() -> None:
    service = StubBooking(free=False)

    with pytest.raises(BusinessLogicException) as raised:
        await service.confirm(_payload(), token="draft-token")

    assert raised.value.error_code == ErrorCode.SLOT_UNAVAILABLE
    assert raised.value.http_status == 409
    assert service.calendar.calls == []


async def test_a_rejected_verdict_never_reaches_the_calendar() -> None:
    service = StubBooking(verdict=RecaptchaVerdict(verified=False, reason="low-score"))

    with pytest.raises(ValidationException) as raised:
        await service.confirm(_payload(), token="draft-token")

    assert raised.value.error_code == ErrorCode.RECAPTCHA_REJECTED
    assert raised.value.field == "recaptcha_token"
    assert service.calendar.calls == []


async def test_a_calendar_that_does_not_answer_is_uncertain_and_keeps_the_lock() -> None:
    service = StubBooking(calendar=FakeCalendly(error=CalendlyUnavailableError("timeout")))

    with pytest.raises(BusinessLogicException) as raised:
        await service.confirm(_payload(), token="draft-token")

    assert raised.value.error_code == ErrorCode.BOOKING_UNCERTAIN
    assert raised.value.http_status == 502
    # Calendly may hold the appointment, so the draft must stay ``confirming``
    # for staff to reconcile rather than return to ``draft`` and be booked twice.
    assert service.releases == 0
    assert service.marks == 1
    assert service.persisted is None


async def test_a_rejected_invitee_hands_the_draft_back() -> None:
    service = StubBooking(calendar=FakeCalendly(error=CalendlyValidationError("start_time is in the past")))

    with pytest.raises(ValidationException) as raised:
        await service.confirm(_payload(), token="draft-token")

    assert raised.value.field == "slot_start"
    assert service.releases == 1
    assert service.persisted is None


async def test_a_location_kind_the_event_type_lacks_is_retried_once() -> None:
    calendar = FakeCalendly(location_kind_error_first=True)
    service = StubBooking(calendar=calendar)

    await service.confirm(_payload(), token="draft-token")

    assert len(calendar.calls) == 2
    assert calendar.calls[0].get("location") == {"kind": "zoom_conference"}
    # The visitor's slot matters more than the room, and staff must be able to
    # see that the appointment has no join link before they dial.
    assert calendar.calls[1].get("location") is None
    assert service.persisted["fallback"] is True


async def test_answers_are_read_from_the_draft_not_the_request() -> None:
    service = StubBooking()

    await service.confirm(_payload(), token="draft-token")

    assert service.persisted["answers"] == {
        "current_accountant_status": ["yes-considering-change"],
        "marketing_source": ["google-website"],
        "services_required": ["type2-pension-forms"],
    }
    assert service.persisted["questions_skipped"] is False


async def test_skip_questions_books_with_no_answers_at_all() -> None:
    service = StubBooking()

    result = await service.confirm(_payload(skip_questions=True), token="draft-token")

    assert service.persisted["answers"] == {}
    assert service.persisted["questions_skipped"] is True
    assert result["questions_skipped"] is True


async def test_consent_is_required_before_the_draft_is_even_read() -> None:
    service = StubBooking()

    with pytest.raises(ValidationException) as raised:
        await service.confirm(_payload(consent=False), token="draft-token")

    assert raised.value.error_code == ErrorCode.REQUIRED_FIELD_MISSING
    assert raised.value.field == "consent"
    assert service.marks == 0


async def test_a_phone_call_without_a_dialable_number_is_rejected() -> None:
    service = StubBooking(
        draft={**DRAFT, "meeting_method": "phone", "telephone": None, "telephone_raw": "n/a"}
    )

    with pytest.raises(ValidationException) as raised:
        await service.confirm(_payload(), token="draft-token")

    assert raised.value.error_code == ErrorCode.INVALID_FORMAT
    assert raised.value.field == "contact.telephone"
    assert service.calendar.calls == []

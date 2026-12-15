"""The staff drawer reads answers as wording, not as slugs.

``_answer_evidence`` is the join between the stored rows and the questionnaire
document: it labels each chosen option, names the section a row belongs to and
lists the questions that were put and left blank. It must survive the two cases
the data model allows — a profession whose section replaces a universal
question, and a profession retired from the catalogue — without ever losing an
answer that is already stored.
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from backend.services.booking.src.api.schemas import (
    BookingDetail,
    BookingSummary,
    ListBookingsResponse,
    PaginationMeta,
)
from backend.services.booking.src.services import booking_service


def _row(question_id: str, section: str, values: list, text=None, position: int = 0) -> dict:
    return {
        "question_id": question_id,
        "section": section,
        "question_label": question_id,
        "answer_type": "multi" if len(values) > 1 else "single",
        "answer_values": values,
        "answer_text": text,
        "position": position,
    }


def test_a_stored_slug_is_labelled_with_the_wording_the_visitor_read() -> None:
    answers, _ = booking_service._answer_evidence(
        "gp-partner",
        [_row("meeting_objective", "universal", ["switch"])],
    )

    assert answers[0]["answer_labels"] == ["Discuss switching from my current accountant"]
    assert answers[0]["section_label"] == "General questions"
    # The slug stays, because that is what reporting queries on.
    assert answers[0]["answer_values"] == ["switch"]


def test_a_profession_section_is_titled_and_its_answers_are_labelled() -> None:
    answers, unanswered = booking_service._answer_evidence(
        "gp-practice",
        [_row("practice_contract_type", "gp-practice", ["gms"])],
    )

    assert answers[0]["answer_labels"] == ["General Medical Services (GMS)"]
    assert answers[0]["section_label"] == "About your practice"
    # The practice's own wording replaces the universal motivation question, so
    # it must not be offered back to staff as something the visitor skipped.
    assert "enquiry_motivation" not in {item["question_id"] for item in unanswered}
    assert "practice_services" in {item["question_id"] for item in unanswered}


def test_an_answered_question_is_not_listed_as_unanswered() -> None:
    _, unanswered = booking_service._answer_evidence(
        "gp-partner",
        [_row("meeting_objective", "universal", ["switch"], position=3)],
    )

    ids = {item["question_id"] for item in unanswered}
    assert "meeting_objective" not in ids
    assert "current_accountant_status" in ids
    # Order follows the form, so the drawer lists blanks the way the wizard asked.
    assert unanswered[0]["question_id"] == "current_accountant_status"


def test_an_unknown_profession_keeps_the_rows_and_offers_no_blanks() -> None:
    answers, unanswered = booking_service._answer_evidence(
        "profession-removed-from-the-catalogue",
        [_row("meeting_objective", "universal", ["switch"])],
    )

    # Nothing is lost: the slug is shown as stored rather than dropped.
    assert answers[0]["answer_labels"] == ["switch"]
    assert answers[0]["section_label"] == "General questions"
    assert unanswered == []


def test_no_profession_at_all_is_tolerated() -> None:
    answers, unanswered = booking_service._answer_evidence(None, [])

    assert answers == []
    assert unanswered == []


def _staff_row() -> dict:
    start = datetime(2026, 12, 15, 14, 30, tzinfo=timezone.utc)
    return {
        "id": uuid4(),
        "booking_ref": "SIAL-261215-K7QP2M",
        "provider": "calendly",
        "status": "booked",
        "start_utc": start,
        "end_utc": start + timedelta(minutes=30),
        "meeting_method": "zoom",
        "profession": "gp-partner",
        "invitee_timezone": "Europe/London",
        "event_type_uri": "https://api.calendly.com/event_types/1",
        "location_kind": "zoom",
        "location_value": "https://zoom.us/j/123",
        "location_fallback": False,
        "questions_skipped": False,
        "join_url": None,
        "cancel_url": "https://calendly.com/cancellations/1",
        "reschedule_url": "https://calendly.com/reschedulings/1",
        "event_uri": "https://api.calendly.com/scheduled_events/1",
        "invitee_uri": "https://api.calendly.com/scheduled_events/1/invitees/1",
        "qualification": {"priority": "high", "tags": ["wants-support"]},
        "lead_id": uuid4(),
        "created_at": start,
        "updated_at": start,
        "first_name": "Alex",
        "last_name": "Shepherd",
        "email": "alex@example.com",
        "telephone": "+447700900123",
        "sector": "medical",
        "source_page": "/salaried-gps/",
        "source": "calendly_sync",
        "cancelled_at": None,
        "cancellation_reason": None,
        "cancelled_by": None,
        "last_synced_at": start,
        "rescheduled_from_id": None,
        "rescheduled_to_id": None,
    }


def test_the_projection_and_the_staff_models_agree() -> None:
    """The router answers with ``BookingDetail(**detail)``, so a column that the
    projection selects must exist on the model — and a model field must be
    filled. Comparing key sets catches drift in either direction, which a
    pydantic parse alone would not, because extra keys are ignored.
    """
    row = _staff_row()
    summary = booking_service._summary(row)

    assert set(summary) == set(BookingSummary.model_fields)

    answers, unanswered = booking_service._answer_evidence(
        row["profession"],
        [
            {
                "question_id": "meeting_objective",
                "section": "universal",
                "question_label": "What are you hoping to achieve from our initial meeting?",
                "answer_type": "single",
                "answer_values": ["switch"],
                "answer_text": None,
                "position": 0,
            }
        ],
    )

    detail = BookingDetail(**{**summary, "answers": answers, "unanswered": unanswered})
    assert detail.booking_ref == "SIAL-261215-K7QP2M"
    assert detail.source == "calendly_sync"
    assert detail.duration_minutes == 30
    assert detail.qualification["priority"] == "high"
    assert detail.answers[0].answer_labels == [
        "Discuss switching from my current accountant"
    ]
    assert detail.answers[0].section_label == "General questions"
    assert {item.question_id for item in detail.unanswered} >= {
        "current_accountant_status"
    }

    page = ListBookingsResponse(
        items=[summary],
        meta=PaginationMeta(
            page=1,
            page_size=10,
            total_items=1,
            total_pages=1,
            has_next=False,
            has_prev=False,
        ),
    )
    assert page.items[0].location_fallback is False

"""Phase 12 acceptance scenarios, turn trace, and exit checks."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from uuid import uuid4

import pytest

from backend.services.chatbot.src.core.events.models import ChatbotEvent
from backend.services.chatbot.src.core.events.trace import TURN_STAGES
from backend.services.chatbot.src.core.events.turn import run_customer_turn
from backend.services.chatbot.src.core.guardrails.validator import CALCULATOR_APOLOGY
from backend.services.chatbot.src.core.rag.service import POLICY_UNAVAILABLE
from backend.services.chatbot.src.core.response.generator import MODEL_FAILURE_REPLY
from backend.services.chatbot.src.domain.models import ChatbotWorkflowExecution
from backend.services.chatbot.src.domains.umrah.questions.custom import (
    DEPARTURE_CITY_EXAMPLE,
)
from backend.services.chatbot.tests.support import SECRET_MESSAGE, Harness

_SRC = Path(__file__).resolve().parents[2] / "src"
_SDK_IMPORTS = (
    "import openai",
    "from openai",
    "import anthropic",
    "from anthropic",
    "import google.generativeai",
    "from google.generativeai",
    "import litellm",
    "from litellm",
    "import groq",
    "from groq",
)
_PRICE_MATH = re.compile(
    r"(?:price|fare|rate|nights)\s*\*\s*\w|\w\s*\*\s*(?:price|fare|rate|nights)"
)

CUSTOM_COMPLETE = {
    "adults": 2,
    "children": 1,
    "infants": 0,
    "departure_city": "Lahore",
    "departure_date": "2026-12-15",
    "return_date": "2026-12-28",
    "makkah_nights": 5,
    "madinah_nights": 4,
    "makkah_hotel_category": "4_star",
    "madinah_hotel_category": "4_star",
    "room_type": "double",
    "sharing_type": "private",
    "transport_type": "sharing",
    "ziyarat_required": False,
}


@pytest.mark.asyncio
async def test_scenario_02_several_fields_are_not_asked_again() -> None:
    harness = Harness()
    harness.seed(lead_type="umrah", sub_type="custom")
    result, _, qualification = await harness.speak(
        "2 adults, Lahore, 15 December 2026 se 28 December 2026.",
        lead_type="umrah",
        sub_type="custom",
        intent="provide_information",
        fields={
            "adults": 2,
            "departure_city": "Lahore",
            "departure_date": "15 December 2026",
            "return_date": "28 December 2026",
        },
        reply="How many nights will you stay in Makkah and in Madinah?",
    )
    assert qualification.fields["adults"] == 2
    assert qualification.fields["departure_city"] == "Lahore"
    assert result.field_names == ("makkah_nights", "madinah_nights")
    for name in ("adults", "departure_city", "departure_date", "return_date"):
        assert name not in result.field_names


@pytest.mark.asyncio
async def test_scenario_03_field_change_writes_one_audit_row() -> None:
    harness = Harness()
    harness.seed(
        lead_type="umrah",
        sub_type="custom",
        fields={"adults": 2, "children": 1, "infants": 0, "departure_city": "Lahore"},
    )
    _, _, qualification = await harness.speak(
        "Adults 4 honge.",
        lead_type="umrah",
        sub_type="custom",
        intent="correct_information",
        corrections=[{"field": "adults", "old_value": 2, "new_value": 4}],
        reply="How many nights will you stay in Makkah and in Madinah?",
    )
    assert qualification.fields["adults"] == 4
    assert qualification.fields["children"] == 1
    assert qualification.fields["departure_city"] == "Lahore"
    adults = [row for row in harness.memory_repo.audits if row.field_name == "adults"]
    assert len(adults) == 1
    assert adults[0].old_value == 2
    assert adults[0].new_value == 4
    assert [row.field_name for row in harness.memory_repo.audits] == ["adults"]


@pytest.mark.asyncio
async def test_scenario_04_side_question_refuses_to_invent_then_resumes() -> None:
    harness = Harness()
    _, qualification = harness.seed(
        lead_type="umrah", sub_type="custom", fields={"adults": 2}
    )
    before = dict(qualification.fields)
    _, outcome, qualification = await harness.speak(
        "Visa policy kya hai?",
        lead_type="umrah",
        sub_type="custom",
        intent="ask_side_question",
        question_topic="knowledge",
        questions=["What is the visa policy?"],
        compose=False,
    )
    assert POLICY_UNAVAILABLE["roman_urdu"] in outcome.reply
    assert qualification.fields == before
    result, _, qualification = await harness.speak(
        "Aage chaliye.",
        lead_type="umrah",
        sub_type="custom",
        intent="provide_information",
        reply="Which city will you depart from?",
    )
    assert qualification.fields == before
    assert result.field_names == ("departure_city",)


@pytest.mark.asyncio
async def test_scenario_05_interrupt_pauses_and_keeps_fields() -> None:
    harness = Harness()
    _, qualification = harness.seed(
        lead_type="umrah",
        sub_type="custom",
        fields={"adults": 2, "departure_city": "Lahore"},
    )
    _, _, qualification = await harness.speak(
        "Makkah hotel kaisa hota hai?",
        lead_type="umrah",
        sub_type="custom",
        intent="ask_side_question",
        question_topic="state",
        questions=["What is the hotel like?"],
        reply="I will come back to the booking.",
    )
    workflow = harness.memory_repo.workflows[
        (qualification.tenant_id, qualification.conversation_id)
    ]
    assert workflow.status == "paused"
    assert workflow.pause_reason == "side_question"
    assert qualification.fields == {"adults": 2, "departure_city": "Lahore"}


@pytest.mark.asyncio
async def test_scenario_06_resume_asks_the_next_missing_field() -> None:
    harness = Harness()
    conversation, qualification = harness.seed(
        lead_type="umrah",
        sub_type="custom",
        fields={"adults": 2, "children": 0, "infants": 0},
    )
    harness.memory_repo.workflows[
        (harness.tenant_id, conversation.id)
    ] = ChatbotWorkflowExecution(
        tenant_id=harness.tenant_id,
        conversation_id=conversation.id,
        workflow_id="umrah.custom",
        status="paused",
        pause_reason="side_question",
    )
    result, outcome, _ = await harness.speak(
        "Departure city Lahore nahi, agli baat.",
        lead_type="umrah",
        sub_type="custom",
        intent="provide_information",
        reply=DEPARTURE_CITY_EXAMPLE,
    )
    workflow = harness.memory_repo.workflows[(harness.tenant_id, conversation.id)]
    assert workflow.status == "running"
    assert workflow.pause_reason is None
    assert result.field_names == ("departure_city",)
    assert outcome.reply == DEPARTURE_CITY_EXAMPLE
    assert qualification.fields["adults"] == 2


@pytest.mark.asyncio
async def test_scenario_07_ambiguous_haan_does_not_guess_a_field() -> None:
    harness = Harness()
    _, qualification = harness.seed(
        lead_type="umrah",
        sub_type="custom",
        fields={"adults": 2, "departure_city": "Lahore"},
    )
    before = dict(qualification.fields)
    result, _, qualification = await harness.speak(
        "haan",
        lead_type="umrah",
        sub_type="custom",
        intent="provide_information",
        questions=["Which detail did you mean?"],
        reply="Which detail did you mean?",
    )
    assert qualification.fields == before
    assert result.questions == ("Which detail did you mean?",)
    assert "haan" not in qualification.fields.values()


@pytest.mark.asyncio
async def test_scenario_08_invalid_dates_keep_the_previous_values() -> None:
    harness = Harness()
    _, qualification = harness.seed(
        lead_type="umrah",
        sub_type="custom",
        fields={
            "adults": 2,
            "departure_city": "Lahore",
            "departure_date": "2026-12-15",
            "return_date": "2026-12-28",
        },
    )
    _, _, qualification = await harness.speak(
        "Wapas 1 December ko.",
        lead_type="umrah",
        sub_type="custom",
        intent="correct_information",
        corrections=[
            {
                "field": "return_date",
                "old_value": "2026-12-28",
                "new_value": "2026-12-01",
            }
        ],
        reply="Please send a return date after the departure date.",
    )
    assert qualification.fields["departure_date"] == "2026-12-15"
    assert qualification.fields["return_date"] == "2026-12-28"
    assert harness.memory_repo.audits == []


@pytest.mark.asyncio
async def test_scenario_09_catalog_packages_come_from_the_tool() -> None:
    harness = Harness()
    harness.seed(
        lead_type="umrah",
        sub_type="catalog",
        fields={
            "adults": 2,
            "departure_city": "Lahore",
            "departure_date": "2026-12-15",
            "return_date": "2026-12-28",
            "hotel_category": "4_star",
        },
    )
    harness.next_result = {
        "success": True,
        "tool": "search_catalog_packages",
        "data": {"packages": [{"name": "December Economy"}]},
    }
    result, outcome, _ = await harness.speak(
        "Packages dikhao.",
        lead_type="umrah",
        sub_type="catalog",
        intent="provide_information",
        reply="December Economy is available.",
    )
    assert result.tool_result is not None
    assert result.tool_result["data"]["packages"][0]["name"] == "December Economy"
    assert outcome.reply == "December Economy is available."
    assert harness.memory_repo.executions[-1].tool_name == "search_catalog_packages"


@pytest.mark.asyncio
async def test_scenario_10_custom_total_comes_from_the_calculator() -> None:
    harness = Harness()
    harness.seed(lead_type="umrah", sub_type="custom", fields=dict(CUSTOM_COMPLETE))
    harness.next_result = {
        "success": True,
        "tool": "calculate_custom_package",
        "data": {"total": 180000, "currency": "PKR"},
    }
    _, outcome, qualification = await harness.speak(
        "Total bata dein.",
        lead_type="umrah",
        sub_type="custom",
        intent="provide_information",
        reply="The total is PKR 180000.",
    )
    assert outcome.reply == "The total is PKR 180000."
    assert qualification.fields["adults"] == 2
    assert harness.memory_repo.executions[-1].tool_name == "calculate_custom_package"


@pytest.mark.asyncio
async def test_scenario_11_flight_creates_a_lead_without_inventing_a_fare() -> None:
    harness = Harness()
    conversation, _ = harness.seed(
        lead_type="flight",
        fields={
            "flight_type": "one_way",
            "destination": "Jeddah",
            "departure_city": "Lahore",
            "departure_date": "2026-12-15",
            "adults": 1,
        },
    )
    lead_id = str(uuid4())
    harness.next_result = {
        "success": True,
        "tool": "quote_flight",
        "data": {"lead_id": lead_id},
    }
    _, outcome, _ = await harness.speak(
        "Flight quote chahiye.",
        lead_type="flight",
        sub_type=None,
        intent="provide_information",
        reply="Your flight request is saved.",
    )
    assert conversation.lead_id is not None
    assert str(conversation.lead_id) == lead_id
    assert "PKR" not in outcome.reply
    assert "500" not in outcome.reply
    names = [event["name"] for event in harness.events.delivered]
    assert ChatbotEvent.LEAD_CREATED.value in names


@pytest.mark.asyncio
async def test_scenario_12_visa_requirements_come_from_the_tool() -> None:
    harness = Harness()
    harness.seed(
        lead_type="visa",
        fields={
            "adults": 2,
            "visa_transport_option": "without_transport",
            "visa_days": 30,
        },
    )
    requirement = "A passport valid for six months is required."
    harness.next_result = {
        "success": True,
        "tool": "quote_visa",
        "data": {"requirements": requirement, "lead_id": str(uuid4())},
    }
    _, outcome, _ = await harness.speak(
        "Visa requirements bata dein.",
        lead_type="visa",
        sub_type=None,
        intent="provide_information",
        reply=requirement,
    )
    assert requirement in outcome.reply
    assert "PKR" not in outcome.reply
    assert harness.memory_repo.executions[-1].tool_name == "quote_visa"


@pytest.mark.asyncio
async def test_scenario_13_hotel_rate_comes_from_the_tool() -> None:
    harness = Harness()
    harness.seed(
        lead_type="hotel",
        fields={
            "makkah_check_in": "2026-12-15",
            "makkah_check_out": "2026-12-20",
            "madinah_declined": True,
            "stay_selected": True,
            "hotel_category": "4_star",
            "room_type": "double",
            "sharing_type": "private",
        },
    )
    harness.next_result = {
        "success": True,
        "tool": "quote_hotel",
        "data": {"total": 12000, "currency": "PKR", "lead_id": str(uuid4())},
    }
    _, outcome, _ = await harness.speak(
        "Hotel rate bata dein.",
        lead_type="hotel",
        sub_type=None,
        intent="provide_information",
        reply="The rate is PKR 12000.",
    )
    assert outcome.reply == "The rate is PKR 12000."
    assert harness.memory_repo.executions[-1].tool_name == "quote_hotel"


@pytest.mark.asyncio
async def test_scenario_14_human_handoff_stores_status_lead_and_summary() -> None:
    harness = Harness()
    conversation, _ = harness.seed(
        lead_type="umrah",
        sub_type="custom",
        fields={"adults": 2, "departure_city": "Lahore"},
    )
    _, _, qualification = await harness.speak(
        "Agent se baat karwa dein.",
        lead_type="umrah",
        sub_type="custom",
        intent="request_human",
        reply="I am connecting you with the team.",
    )
    assert conversation.status == "human_handoff"
    assert conversation.lead_id == harness.leads.lead_id
    assert harness.leads.created == 1
    summary = harness.memory_repo.summaries[
        (qualification.tenant_id, qualification.conversation_id)
    ].summary
    assert summary["filled_fields"]["adults"] == 2
    assert summary["filled_fields"]["departure_city"] == "Lahore"
    assert harness.flags.active[(harness.tenant_id, harness.chat_id)] is False
    names = [event["name"] for event in harness.events.delivered]
    assert ChatbotEvent.HUMAN_HANDOFF_REQUESTED.value in names
    dumped = str(harness.events.delivered)
    assert harness.phone_number not in dumped


@pytest.mark.asyncio
async def test_scenario_15_broken_model_json_writes_no_fields() -> None:
    harness = Harness()
    _, qualification = harness.seed(
        lead_type="umrah",
        sub_type="custom",
        fields={"adults": 2},
    )
    before = dict(qualification.fields)
    _, outcome, qualification = await harness.speak(
        "NOT JSON",
        lead_type="umrah",
        sub_type="custom",
        intent="provide_information",
        model_failed=True,
    )
    assert qualification.fields == before
    assert outcome.reply == MODEL_FAILURE_REPLY


@pytest.mark.asyncio
async def test_scenario_16_tool_failure_keeps_state_and_apologizes() -> None:
    harness = Harness()
    _, qualification = harness.seed(
        lead_type="umrah", sub_type="custom", fields=dict(CUSTOM_COMPLETE)
    )
    before = dict(qualification.fields)
    harness.next_result = {
        "success": False,
        "tool": "calculate_custom_package",
        "data": {"error_code": "calculator_unavailable"},
    }
    _, outcome, qualification = await harness.speak(
        "Total bata dein.",
        lead_type="umrah",
        sub_type="custom",
        intent="provide_information",
        compose=False,
    )
    assert qualification.fields == before
    assert outcome.reply == CALCULATOR_APOLOGY["roman_urdu"]
    assert "500" not in outcome.reply
    assert "PackageCalculation" not in outcome.reply


@pytest.mark.asyncio
async def test_scenario_18_actor_context_reaches_the_same_workflow() -> None:
    fields = {
        "flight_type": "one_way",
        "destination": "Jeddah",
        "departure_city": "Lahore",
        "departure_date": "2026-12-15",
        "adults": 1,
    }
    client = Harness()
    client.seed(lead_type="flight", fields=dict(fields))
    client.next_result = {
        "success": True,
        "tool": "quote_flight",
        "data": {"lead_id": str(uuid4())},
    }
    await client.speak(
        "Quote.",
        lead_type="flight",
        sub_type=None,
        intent="provide_information",
        reply="Saved.",
        pricing_context="client",
    )
    agent = Harness()
    agent.seed(lead_type="flight", fields=dict(fields))
    agent.next_result = {
        "success": True,
        "tool": "quote_flight",
        "data": {"lead_id": str(uuid4())},
    }
    await agent.speak(
        "Quote.",
        lead_type="flight",
        sub_type=None,
        intent="provide_information",
        reply="Saved.",
        pricing_context="agent",
    )
    assert client.calls[0].pricing_context == "client"
    assert agent.calls[0].pricing_context == "agent"
    assert client.memory_repo.executions[-1].tool_name == "quote_flight"
    assert agent.memory_repo.executions[-1].tool_name == "quote_flight"
    client_workflow = next(iter(client.memory_repo.workflows.values()))
    agent_workflow = next(iter(agent.memory_repo.workflows.values()))
    assert client_workflow.workflow_id == agent_workflow.workflow_id == "flight.inquiry"


@pytest.mark.asyncio
async def test_traced_turn_records_every_stage_without_personal_data(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    conversation, _ = harness.seed(
        lead_type="umrah", sub_type="custom", fields={"adults": 2}
    )
    message_id = harness.remember_message(SECRET_MESSAGE)
    harness.transport.responses = [
        '{"lead_type":"umrah","sub_type":"custom","intent":"provide_information","confidence":0.9}',
        '{"intent":"provide_information","extracted_fields":{},"corrections":[],"questions":[],"confidence":0.9}',
        '{"language":"roman_urdu","switched":false}',
        '{"reply":"Which city will you depart from?"}',
    ]
    turn_logger = logging.getLogger("backend.services.chatbot.src.core.events.trace")
    turn_logger.addHandler(caplog.handler)
    with caplog.at_level(logging.INFO):
        completed = await run_customer_turn(
            tenant_id=harness.tenant_id,
            channel="whatsapp",
            phone_number=harness.phone_number,
            whatsapp_chat_id=harness.chat_id,
            message=SECRET_MESSAGE,
            conversation_id=conversation.id,
            service=harness.service,
            orchestrator=harness.orchestrator,
            generator=harness.generator,
            events=harness.events,
        )
    assert set(completed.trace.stages) == set(TURN_STAGES)
    assert completed.trace.message_id == message_id
    assert completed.trace.conversation_id == conversation.id
    assert completed.trace.tenant_id == harness.tenant_id
    assert completed.trace.actor_type == "client"
    assert completed.trace.intent == "provide_information"
    assert completed.trace.workflow_id == "umrah.custom"
    assert completed.trace.latency_ms is not None
    turn_logs = [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("chatbot.turn ")
    ]
    assert turn_logs
    combined = "\n".join(turn_logs)
    assert SECRET_MESSAGE not in combined
    assert harness.phone_number not in combined
    dumped = str(harness.events.delivered)
    assert SECRET_MESSAGE not in dumped
    assert harness.phone_number not in dumped
    assert ChatbotEvent.MESSAGE_RECEIVED.value in dumped
    assert ChatbotEvent.INTENT_DETECTED.value in dumped


def test_exit_checks_keep_models_prompts_and_prices_out_of_the_engine() -> None:
    """No vendor SDK, no SQL in prompts, and no price arithmetic in the chatbot."""
    offenders: list[str] = []
    for path in _SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if any(token in stripped for token in _SDK_IMPORTS):
                offenders.append(f"{path.name}: {stripped}")
            if _PRICE_MATH.search(stripped):
                offenders.append(f"{path.name}: {stripped}")
    assert offenders == []
    prompts = (
        _SRC / "core" / "extraction" / "prompts.py",
        _SRC / "core" / "intent" / "classifier.py",
    )
    for path in prompts:
        text = path.read_text(encoding="utf-8")
        assert "SELECT " not in text
        assert "INSERT INTO" not in text
    classifier = (_SRC / "core" / "intent" / "classifier.py").read_text(
        encoding="utf-8"
    )
    assert " in message" not in classifier
    assert "haan" not in classifier

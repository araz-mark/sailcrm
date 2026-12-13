"""Run one turn through understanding, the workflow engine, and persistence."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from backend.services.chatbot.src.base.exceptions import LlmOutputError
from backend.services.chatbot.src.core.context.models import TranscriptMessage
from backend.services.chatbot.src.core.conversation.repository import (
    ConversationRepository,
)
from backend.services.chatbot.src.core.events.models import ChatbotEvent
from backend.services.chatbot.src.core.events.publisher import EventPublisher
from backend.services.chatbot.src.core.events.trace import (
    INFORMATION_EXTRACTED,
    INTENT_DETECTED,
    KNOWLEDGE_RETRIEVED,
    TOOL_EXECUTED,
    VALIDATION_APPLIED,
    WORKFLOW_DECIDED,
    TurnTrace,
    mark,
)
from backend.services.chatbot.src.core.handoff.models import cause_for_turn
from backend.services.chatbot.src.core.handoff.service import HandoffService
from backend.services.chatbot.src.core.intent.models import CustomerIntent
from backend.services.chatbot.src.core.memory.service import MemoryService
from backend.services.chatbot.src.core.rag.models import RetrievalOutcome
from backend.services.chatbot.src.core.rag.service import RagService
from backend.services.chatbot.src.core.tools.executor import ToolExecutor
from backend.services.chatbot.src.core.understanding import (
    Interpretation,
    UnderstandingService,
)
from backend.services.chatbot.src.core.validation.models import ClarificationRequest
from backend.services.chatbot.src.core.workflow.engine import WorkflowEngine
from backend.services.chatbot.src.core.workflow.models import (
    WorkflowDecision,
    WorkflowDefinition,
)
from backend.services.chatbot.src.core.workflow.transitions import WorkflowTransitions
from backend.services.chatbot.src.domain.enums import (
    PricingContext,
    QualificationStatus,
    WorkflowAction,
)

ToolHandler = Callable[..., dict[str, Any]]
from backend.services.chatbot.src.domain.models import ChatbotQualification
from backend.services.chatbot.src.domains.registry import DomainRegistry


@dataclass(frozen=True)
class OrchestratorResult:
    """Persisted turn outcome. The customer sentence is a later phase."""

    action: str | None
    missing_fields: tuple[str, ...]
    field_name: str | None = None
    field_names: tuple[str, ...] = ()
    hint: str | None = None
    tool_result: dict[str, Any] | None = None
    workflow_status: str | None = None
    model_failed: bool = False
    questions: tuple[str, ...] = ()
    user_request: str | None = None
    passages: tuple[str, ...] = ()
    retrieval_failed: bool = False
    intent: str | None = None


class Orchestrator:
    """Choose and store the next workflow action for one customer message.

    Tools that are not implemented yet return a structured failure. Qualification
    fields already accepted stay stored.
    """

    def __init__(
        self,
        understanding: UnderstandingService,
        registry: DomainRegistry,
        memory: MemoryService,
        engine: WorkflowEngine | None = None,
        transitions: WorkflowTransitions | None = None,
        tools: dict[str, ToolHandler] | None = None,
        executor: ToolExecutor | None = None,
        conversations: ConversationRepository | None = None,
        rag: RagService | None = None,
        handoff: HandoffService | None = None,
        events: EventPublisher | None = None,
    ) -> None:
        self._understanding = understanding
        self._registry = registry
        self._memory = memory
        self._engine = engine or WorkflowEngine()
        self._transitions = transitions or WorkflowTransitions()
        self._tools = dict(tools or {})
        self._executor = executor
        self._conversations = conversations
        self._rag = rag
        self._handoff = handoff
        self._events = events

    async def handle_turn(
        self,
        qualification: ChatbotQualification,
        *,
        message: str,
        recent_messages: list[TranscriptMessage] | None = None,
        whatsapp_message_id: UUID | None = None,
        pricing_context: str = PricingContext.CLIENT.value,
        trace: TurnTrace | None = None,
    ) -> OrchestratorResult:
        """Understand the message, choose one action, and persist workflow state."""
        workflow = await self._memory.get_workflow(
            qualification.tenant_id,
            qualification.conversation_id,
        )
        workflow_id = workflow.workflow_id if workflow is not None else None
        try:
            interpretation = await self._understanding.interpret(
                qualification,
                message=message,
                workflow_id=workflow_id,
                missing_fields=list(qualification.missing_fields or []),
                recent_messages=recent_messages,
                whatsapp_message_id=whatsapp_message_id,
            )
        except LlmOutputError:
            if trace is not None:
                trace.validation_outcome = "model_failed"
                trace.workflow_detail = {"model_failed": True}
            return OrchestratorResult(
                action=None,
                missing_fields=tuple(qualification.missing_fields or []),
                model_failed=True,
            )
        retrieved = await self._retrieve(
            qualification.tenant_id,
            message,
            interpretation,
        )
        mark(trace, KNOWLEDGE_RETRIEVED)
        if trace is not None:
            trace.knowledge_detail = {
                "retrieval_failed": retrieved.unavailable,
                "passages": list(retrieved.passages),
            }
        if interpretation.intent.topic_switch:
            await self._remember_previous_inquiry(qualification, interpretation)
            interpretation = await self._understanding.begin_switched_inquiry(
                qualification,
                interpretation,
                whatsapp_message_id=whatsapp_message_id,
            )
        intent_value = interpretation.intent.classification.intent.value
        await self._note_understanding(qualification, interpretation, trace)
        definition = self._registry.resolve(
            qualification.lead_type,
            qualification.sub_type,
        )
        if definition is None:
            action = WorkflowAction.CLARIFY.value
            if intent_value == CustomerIntent.REQUEST_HUMAN.value:
                action = WorkflowAction.HANDOFF.value
            mark(trace, WORKFLOW_DECIDED)
            mark(trace, TOOL_EXECUTED)
            if trace is not None:
                trace.workflow_detail = {
                    "workflow_id": None,
                    "action": action,
                    "reason": "no workflow matched this lead type",
                    "questions": list(interpretation.extraction.questions),
                    "user_request": interpretation.extraction.user_request,
                }
            result = OrchestratorResult(
                action=action,
                missing_fields=tuple(qualification.missing_fields or []),
                questions=tuple(interpretation.extraction.questions),
                user_request=interpretation.extraction.user_request,
                passages=retrieved.passages,
                retrieval_failed=retrieved.unavailable,
                intent=intent_value,
            )
            await self._maybe_handoff(qualification, result, pricing_context)
            return result
        decision = self._engine.decide(
            fields=dict(qualification.fields or {}),
            definition=definition,
        )
        decision = _with_field_clarification(decision, interpretation)
        execution = await self._memory.ensure_workflow(
            tenant_id=qualification.tenant_id,
            conversation_id=qualification.conversation_id,
            workflow_id=definition.workflow_id,
        )
        decision = self._transitions.apply(
            execution,
            intent=interpretation.intent.classification.intent.value,
            decision=decision,
        )
        mark(trace, WORKFLOW_DECIDED)
        if trace is not None:
            trace.workflow_id = definition.workflow_id
            trace.workflow_detail = {
                "workflow_id": definition.workflow_id,
                "action": decision.action,
                "field_name": decision.field_name,
                "field_names": list(decision.field_names),
                "hint": decision.hint,
                "missing_fields": list(decision.missing_fields),
                "tool_name": decision.tool_name,
                "workflow_status": execution.status,
                "questions": list(interpretation.extraction.questions),
                "user_request": interpretation.extraction.user_request,
            }
        qualification.missing_fields = list(decision.missing_fields)
        if decision.missing_fields:
            qualification.status = QualificationStatus.QUALIFYING.value
        else:
            qualification.status = QualificationStatus.COMPLETE.value
            if self._events is not None:
                await self._events.publish(
                    ChatbotEvent.QUALIFICATION_COMPLETED,
                    {
                        "tenant_id": qualification.tenant_id,
                        "conversation_id": str(qualification.conversation_id),
                    },
                )
        await self._memory.flush()
        tool_result = await self._dispatch_tool(
            decision,
            definition=definition,
            qualification=qualification,
            pricing_context=pricing_context,
            whatsapp_message_id=whatsapp_message_id,
        )
        mark(trace, TOOL_EXECUTED)
        if trace is not None:
            trace.tool_name = decision.tool_name
            if tool_result is not None:
                trace.tool_success = bool(tool_result.get("success"))
                trace.tool_detail = dict(tool_result)
        result = OrchestratorResult(
            action=decision.action,
            missing_fields=decision.missing_fields,
            field_name=decision.field_name,
            field_names=decision.field_names,
            hint=decision.hint,
            tool_result=tool_result,
            workflow_status=execution.status,
            questions=tuple(interpretation.extraction.questions),
            user_request=interpretation.extraction.user_request,
            passages=retrieved.passages,
            retrieval_failed=retrieved.unavailable,
            intent=intent_value,
        )
        await self._maybe_handoff(qualification, result, pricing_context)
        return result

    async def _note_understanding(
        self,
        qualification: ChatbotQualification,
        interpretation: Interpretation,
        trace: TurnTrace | None,
    ) -> None:
        """Record intent, extraction, and validation without the message text."""
        mark(trace, INTENT_DETECTED)
        mark(trace, INFORMATION_EXTRACTED)
        mark(trace, VALIDATION_APPLIED)
        intent_value = interpretation.intent.classification.intent.value
        outcome = _validation_label(interpretation)
        if trace is not None:
            trace.intent = intent_value
            trace.validation_outcome = outcome
            classification = interpretation.intent.classification
            lead_type = classification.lead_type
            trace.intent_detail = {
                "lead_type": lead_type.value if lead_type is not None else None,
                "sub_type": classification.sub_type,
                "intent": intent_value,
                "confidence": classification.confidence,
                "topic_switch": interpretation.intent.topic_switch,
            }
            trace.extraction_detail = interpretation.extraction.model_dump(mode="json")
            validation = interpretation.validation
            trace.validation_detail = {
                "accepted": dict(validation.accepted),
                "clarifications": [
                    {"field": item.field, "reason": item.reason}
                    for item in validation.clarifications
                ],
                "removed": list(validation.removed),
                "questions": list(validation.questions),
                "user_request": validation.user_request,
                "action": validation.action,
            }
        if self._events is None:
            return
        body = {
            "tenant_id": qualification.tenant_id,
            "conversation_id": str(qualification.conversation_id),
        }
        await self._events.publish(
            ChatbotEvent.INTENT_DETECTED,
            {**body, "intent": intent_value},
        )
        fields = list(interpretation.validation.accepted)
        await self._events.publish(
            ChatbotEvent.INFORMATION_EXTRACTED,
            {**body, "fields": fields},
        )
        if fields:
            await self._events.publish(
                ChatbotEvent.QUALIFICATION_UPDATED,
                {**body, "fields": fields},
            )

    async def _maybe_handoff(
        self,
        qualification: ChatbotQualification,
        result: OrchestratorResult,
        pricing_context: str,
    ) -> None:
        """Stop the bot when this turn asked for a person or finished qualification."""
        if self._handoff is None:
            return
        tool_success = None
        if result.tool_result is not None:
            tool_success = bool(result.tool_result.get("success"))
        cause = cause_for_turn(
            action=result.action,
            intent=result.intent,
            missing_fields=result.missing_fields,
            tool_success=tool_success,
            model_failed=result.model_failed,
        )
        if cause is None:
            return
        await self._handoff.apply(
            tenant_id=qualification.tenant_id,
            conversation_id=qualification.conversation_id,
            cause=cause,
            intent=result.intent,
            tool_result=result.tool_result,
            pricing_context=pricing_context,
        )

    async def _retrieve(
        self,
        tenant_id: str,
        message: str,
        interpretation: Interpretation,
    ) -> RetrievalOutcome:
        """Search knowledge when this message is not a price or a stored field."""
        if self._rag is None:
            return RetrievalOutcome()
        topic = interpretation.extraction.question_topic
        return await self._rag.retrieve(
            tenant_id=tenant_id,
            query=message,
            intent=interpretation.intent.classification.intent.value,
            question_topic=topic.value if topic is not None else None,
        )

    async def _remember_previous_inquiry(
        self,
        qualification: ChatbotQualification,
        interpretation: Interpretation,
    ) -> None:
        """Keep the in-progress inquiry in the summary when the topic changes."""
        existing = await self._memory.get_summary(
            qualification.tenant_id,
            qualification.conversation_id,
        )
        current = dict(existing.summary) if existing is not None else {}
        context = list(current.get("important_context") or [])
        context.append("topic_switch")
        await self._memory.save_summary(
            tenant_id=qualification.tenant_id,
            conversation_id=qualification.conversation_id,
            summary={
                "customer_intent": interpretation.intent.classification.intent.value,
                "lead_type": qualification.lead_type,
                "sub_type": qualification.sub_type,
                "requirements": dict(qualification.fields or {}),
                "preferences": list(current.get("preferences") or []),
                "open_questions": list(qualification.missing_fields or []),
                "important_context": context,
            },
        )

    async def _dispatch_tool(
        self,
        decision: WorkflowDecision,
        *,
        definition: WorkflowDefinition,
        qualification: ChatbotQualification,
        pricing_context: str,
        whatsapp_message_id: UUID | None,
    ) -> dict[str, Any] | None:
        """Call the executor when one is configured. Otherwise use the local map."""
        if decision.action != WorkflowAction.CALL_TOOL.value or not decision.tool_name:
            return None
        fields = dict(qualification.fields or {})
        if self._executor is None:
            return self._run_tool(
                decision,
                tenant_id=qualification.tenant_id,
                pricing_context=pricing_context,
                fields=fields,
            )
        phone_number = None
        lead_id = None
        if self._conversations is not None:
            conversation = await self._conversations.get_by_id(
                qualification.tenant_id,
                qualification.conversation_id,
            )
            if conversation is not None:
                phone_number = conversation.phone_number
                lead_id = conversation.lead_id
        summary_row = await self._memory.get_summary(
            qualification.tenant_id,
            qualification.conversation_id,
        )
        summary = dict(summary_row.summary) if summary_row is not None else {}
        return await self._executor.execute(
            decision.tool_name,
            allowed_tools=definition.allowed_tools,
            payload={
                "tenant_id": qualification.tenant_id,
                "pricing_context": pricing_context,
                "qualification": fields,
                "conversation_id": qualification.conversation_id,
                "phone_number": phone_number,
                "lead_id": lead_id,
                "lead_type": qualification.lead_type,
                "sub_type": qualification.sub_type,
                "summary": summary,
                "missing_fields": list(decision.missing_fields),
            },
            whatsapp_message_id=whatsapp_message_id,
        )

    def _run_tool(
        self,
        decision: WorkflowDecision,
        *,
        tenant_id: str,
        pricing_context: str,
        fields: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Call a registered tool. An unknown name keeps the structured failure."""
        if decision.action != WorkflowAction.CALL_TOOL.value or not decision.tool_name:
            return None
        handler = self._tools.get(decision.tool_name)
        if handler is None:
            return {
                "success": False,
                "tool": decision.tool_name,
                "data": {"reason": "not_implemented"},
            }
        return handler(
            tenant_id=tenant_id,
            pricing_context=pricing_context,
            qualification=fields,
        )


def _validation_label(interpretation: Interpretation) -> str:
    """accepted, clarify, or rejected — never the field values."""
    if interpretation.validation.clarifications:
        return "clarify"
    if interpretation.validation.accepted:
        return "accepted"
    return "rejected"


def _with_field_clarification(
    decision: WorkflowDecision,
    interpretation: Interpretation,
) -> WorkflowDecision:
    rejected = [
        item
        for item in interpretation.validation.clarifications
        if item.field != "question"
    ]
    if not rejected:
        return decision
    first: ClarificationRequest = rejected[0]
    return WorkflowDecision.clarify(
        decision.missing_fields,
        field_name=first.field,
        field_names=(first.field,),
        hint=first.reason,
    )

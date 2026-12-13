"""Pause and resume one workflow execution row."""

from __future__ import annotations

from backend.services.chatbot.src.core.intent.models import CustomerIntent
from backend.services.chatbot.src.core.workflow.models import WorkflowDecision
from backend.services.chatbot.src.domain.enums import WorkflowAction, WorkflowStatus
from backend.services.chatbot.src.domain.models import ChatbotWorkflowExecution

_RESUME_INTENTS = frozenset(
    {
        CustomerIntent.PROVIDE_INFORMATION.value,
        CustomerIntent.CORRECT_INFORMATION.value,
        CustomerIntent.SELECT_OPTION.value,
    }
)


class WorkflowTransitions:
    """Interrupt support is a status on the current workflow row."""

    def apply(
        self,
        execution: ChatbotWorkflowExecution,
        *,
        intent: str,
        decision: WorkflowDecision,
    ) -> WorkflowDecision:
        """Pause for a side question or human request. Resume the same missing list."""
        if intent == CustomerIntent.ASK_SIDE_QUESTION.value:
            execution.status = WorkflowStatus.PAUSED.value
            execution.pause_reason = "side_question"
            execution.last_action = WorkflowAction.CLARIFY.value
            return WorkflowDecision.clarify(
                decision.missing_fields,
                field_name=decision.field_name,
                field_names=decision.field_names,
                hint=decision.hint,
            )
        if intent == CustomerIntent.REQUEST_HUMAN.value:
            execution.status = WorkflowStatus.PAUSED.value
            execution.pause_reason = "request_human"
            execution.last_action = WorkflowAction.HANDOFF.value
            return WorkflowDecision(
                action=WorkflowAction.HANDOFF.value,
                missing_fields=decision.missing_fields,
                field_name=decision.field_name,
                field_names=decision.field_names,
                hint=decision.hint,
            )
        if (
            execution.status == WorkflowStatus.PAUSED.value
            and intent in _RESUME_INTENTS
        ):
            execution.status = WorkflowStatus.RUNNING.value
            execution.pause_reason = None
        execution.last_action = decision.action
        if decision.action == WorkflowAction.COMPLETE.value:
            execution.status = WorkflowStatus.COMPLETED.value
            execution.pause_reason = None
        elif execution.status != WorkflowStatus.PAUSED.value:
            execution.status = WorkflowStatus.RUNNING.value
            execution.pause_reason = None
        return decision

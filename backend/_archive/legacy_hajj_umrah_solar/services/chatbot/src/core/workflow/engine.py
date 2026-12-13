"""Choose the next workflow action from a definition and stored fields."""

from __future__ import annotations

from typing import Any

from backend.services.chatbot.src.core.workflow.models import (
    ConditionalField,
    QuestionGroup,
    WorkflowDecision,
    WorkflowDefinition,
)
from backend.services.chatbot.src.domain.enums import WorkflowAction


class WorkflowEngine:
    """Recompute missing fields and return one action.

    The engine does not read the customer message and does not store a
    question number. A definition with question groups asks every still-missing
    field in the next unfinished group. A definition without groups asks the
    first missing field.
    """

    def decide(
        self,
        *,
        fields: dict[str, Any],
        definition: WorkflowDefinition,
    ) -> WorkflowDecision:
        """Return the next action for this qualification and workflow schema."""
        missing = _ordered_missing(fields, definition)
        if missing:
            asked = _fields_to_ask(missing, definition)
            return WorkflowDecision(
                action=WorkflowAction.ASK_FIELD.value,
                missing_fields=tuple(missing),
                field_name=asked[0],
                field_names=asked,
                hint=_hint(definition, asked),
            )
        tool_name = definition.completion_tool
        if tool_name and tool_name in definition.allowed_tools:
            return WorkflowDecision(
                action=WorkflowAction.CALL_TOOL.value,
                missing_fields=(),
                tool_name=tool_name,
            )
        return WorkflowDecision(
            action=WorkflowAction.COMPLETE.value,
            missing_fields=(),
        )


def _ordered_missing(
    fields: dict[str, Any],
    definition: WorkflowDefinition,
) -> list[str]:
    missing = [
        name for name in _active_fields(fields, definition) if _is_empty(fields, name)
    ]
    prerequisites = _prerequisites(definition)
    ordered: list[str] = []
    remaining = list(missing)
    while remaining:
        next_name = next(
            (
                name
                for name in remaining
                if not (prerequisites.get(name, set()) & set(remaining))
            ),
            None,
        )
        if next_name is None:
            ordered.extend(remaining)
            break
        ordered.append(next_name)
        remaining.remove(next_name)
    return ordered


def _active_fields(
    fields: dict[str, Any],
    definition: WorkflowDefinition,
) -> list[str]:
    """Required fields, plus conditional fields whose stored condition matches."""
    names = list(definition.required_fields)
    seen = set(names)
    for conditional in definition.conditional_fields:
        if conditional.field in seen or not _condition_met(fields, conditional):
            continue
        names.append(conditional.field)
        seen.add(conditional.field)
    return names


def _condition_met(fields: dict[str, Any], conditional: ConditionalField) -> bool:
    if conditional.unless:
        for key, expected in conditional.unless:
            if fields.get(key) == expected:
                return False
        return True
    if not conditional.when:
        return False
    for key, expected in conditional.when:
        if key not in fields or fields[key] != expected:
            return False
    return True


def _fields_to_ask(
    missing: list[str],
    definition: WorkflowDefinition,
) -> tuple[str, ...]:
    """One field when no groups are declared, otherwise the next open group."""
    if not definition.question_groups:
        return (missing[0],)
    group = _next_group(missing, definition)
    group_fields = set(group.fields)
    asked = tuple(name for name in missing if name in group_fields)
    if asked:
        return asked
    return (missing[0],)


def _next_group(missing: list[str], definition: WorkflowDefinition) -> QuestionGroup:
    """The earliest unfinished group whose prerequisites are not still missing."""
    missing_set = set(missing)
    prerequisites = _prerequisites(definition)
    grouped = {name for group in definition.question_groups for name in group.fields}
    candidates = [
        group
        for group in definition.question_groups
        if any(name in missing_set for name in group.fields)
    ]
    for name in missing:
        if name not in grouped:
            candidates.append(QuestionGroup(fields=(name,)))
    for group in candidates:
        if not _group_blocked(group, missing_set, prerequisites):
            return group
    return candidates[0]


def _group_blocked(
    group: QuestionGroup,
    missing: set[str],
    prerequisites: dict[str, set[str]],
) -> bool:
    """True when a missing field in the group waits on a field outside the group."""
    inside = set(group.fields)
    for name in group.fields:
        if name not in missing:
            continue
        if (prerequisites.get(name, set()) & missing) - inside:
            return True
    return False


def _prerequisites(definition: WorkflowDefinition) -> dict[str, set[str]]:
    prerequisites: dict[str, set[str]] = {}
    for earlier, later in definition.dependencies:
        prerequisites.setdefault(later, set()).add(earlier)
    return prerequisites


def _hint(definition: WorkflowDefinition, asked: tuple[str, ...]) -> str:
    for group in definition.question_groups:
        if set(asked) <= set(group.fields) and group.hint:
            return group.hint
    return definition.hints.get(asked[0], asked[0])


def _is_empty(fields: dict[str, Any], name: str) -> bool:
    if name not in fields:
        return True
    value = fields[name]
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    return False

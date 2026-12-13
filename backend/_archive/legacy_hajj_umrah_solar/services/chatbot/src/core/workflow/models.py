"""Schema-driven workflow definitions and the action the engine returns."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.services.chatbot.src.domain.enums import WorkflowAction


@dataclass(frozen=True)
class ConditionalField:
    """A field that is required only when every ``when`` pair matches storage.

    ``when`` entries are ``(field_name, expected_value)``. The field stays out
    of the missing list until those stored values match.
    """

    field: str
    when: tuple[tuple[str, Any], ...]
    unless: tuple[tuple[str, Any], ...] = ()

    @staticmethod
    def when_equals(field: str, **expected: Any) -> ConditionalField:
        """Build a condition from keyword pairs, such as ``ziyarat_required=True``."""
        return ConditionalField(field, tuple(expected.items()))

    @staticmethod
    def required_unless(field: str, **blocked: Any) -> ConditionalField:
        """Require ``field`` until a stored pair matches, such as ``makkah_declined=True``."""
        return ConditionalField(field, when=(), unless=tuple(blocked.items()))


@dataclass(frozen=True)
class QuestionGroup:
    """Fields one customer question covers.

    The group is finished when none of its fields are still missing. Optional
    fields are not missing, so they do not keep the group open.
    """

    fields: tuple[str, ...]
    hint: str = ""


@dataclass(frozen=True)
class WorkflowDefinition:
    """Required information and tool permission for one lead type and subtype.

    ``dependencies`` pairs are ``(earlier_field, later_field)``. When both are
    missing, the earlier field is chosen first. A question group is asked as
    one step. Hints are short labels. The customer sentence is produced later.
    """

    workflow_id: str
    lead_type: str
    sub_type: str | None
    required_fields: tuple[str, ...]
    optional_fields: tuple[str, ...] = ()
    conditional_fields: tuple[ConditionalField, ...] = ()
    question_groups: tuple[QuestionGroup, ...] = ()
    dependencies: tuple[tuple[str, str], ...] = ()
    allowed_tools: tuple[str, ...] = ()
    completion_tool: str | None = None
    hints: dict[str, str] = field(default_factory=dict)

    def collectible_fields(self) -> frozenset[str]:
        """Every field this workflow may store. Extraction may not add others."""
        names: set[str] = set(self.required_fields)
        names.update(self.optional_fields)
        for conditional in self.conditional_fields:
            names.add(conditional.field)
            names.update(key for key, _value in conditional.when)
            names.update(key for key, _value in conditional.unless)
        for group in self.question_groups:
            names.update(group.fields)
        for earlier, later in self.dependencies:
            names.add(earlier)
            names.add(later)
        return frozenset(names)


@dataclass(frozen=True)
class WorkflowDecision:
    """One next step. This is not a question script.

    ``field_names`` is every still-missing field in the chosen question group.
    ``field_name`` is the first of those names. Definitions without groups
    return a single name in both.
    """

    action: str
    missing_fields: tuple[str, ...]
    field_name: str | None = None
    field_names: tuple[str, ...] = ()
    hint: str | None = None
    tool_name: str | None = None

    @staticmethod
    def clarify(
        missing_fields: tuple[str, ...],
        *,
        field_name: str | None = None,
        field_names: tuple[str, ...] | None = None,
        hint: str | None = None,
    ) -> WorkflowDecision:
        """A clarification that keeps the current missing-field list."""
        names = field_names
        if names is None and field_name is not None:
            names = (field_name,)
        return WorkflowDecision(
            action=WorkflowAction.CLARIFY.value,
            missing_fields=missing_fields,
            field_name=field_name,
            field_names=names or (),
            hint=hint,
        )

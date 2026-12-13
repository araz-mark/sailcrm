"""Content lifecycle shared by every publishing domain.

The states are domain-neutral: CMS pages, posts and pricing documents all move
DRAFT → VALIDATED → PUBLISHED → ACTIVE → ARCHIVED, and an archived record is
immutable. Nothing here knows about companies or tenants.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, Mapping, Optional

_LIFECYCLE_TIMESTAMP_FIELDS = ("validated_at", "published_at", "activated_at", "archived_at")


class LifecycleState(str, Enum):
    """Publishing states, in order."""

    DRAFT = "draft"
    VALIDATED = "validated"
    PUBLISHED = "published"
    ACTIVE = "active"
    ARCHIVED = "archived"


class InvalidLifecycleTransition(ValueError):
    """Raised when a state change is not allowed by the lifecycle."""


# Allowed forward/backward moves. A record can be re-validated after edits and
# re-published after being taken down; anything else is a mistake.
_ALLOWED_TRANSITIONS: Dict[LifecycleState, frozenset[LifecycleState]] = {
    LifecycleState.DRAFT: frozenset({LifecycleState.VALIDATED}),
    LifecycleState.VALIDATED: frozenset({LifecycleState.PUBLISHED, LifecycleState.DRAFT}),
    LifecycleState.PUBLISHED: frozenset(
        {LifecycleState.ACTIVE, LifecycleState.ARCHIVED, LifecycleState.DRAFT}
    ),
    LifecycleState.ACTIVE: frozenset({LifecycleState.PUBLISHED, LifecycleState.ARCHIVED}),
    LifecycleState.ARCHIVED: frozenset(),
}


def parse_lifecycle_state(value: Any) -> LifecycleState:
    """Coerce a stored value (enum name, enum value or string) to a state."""
    if isinstance(value, LifecycleState):
        return value
    if isinstance(value, Enum):
        value = value.value
    text = str(value or "").strip().lower()
    for state in LifecycleState:
        if text in (state.value, state.name.lower()):
            return state
    raise InvalidLifecycleTransition(f"Unknown lifecycle state: {value!r}")


def validate_transition(current: Any, target: Any) -> LifecycleState:
    """Validate and return the target state."""
    source = parse_lifecycle_state(current)
    destination = parse_lifecycle_state(target)
    if destination not in _ALLOWED_TRANSITIONS[source]:
        raise InvalidLifecycleTransition(
            f"Cannot move from {source.value} to {destination.value}"
        )
    return destination


def is_immutable(value: Any) -> bool:
    """Archived records may not be edited."""
    return parse_lifecycle_state(value) is LifecycleState.ARCHIVED


def require_cumulative_lifecycle_timestamps(
    timestamps: Mapping[str, Optional[datetime]],
) -> None:
    """Reject records whose lifecycle timestamps are out of order.

    Once ``published_at`` exists, ``validated_at`` must too — otherwise the
    audit trail cannot explain how the record reached that state.
    """
    seen_missing = False
    for field in _LIFECYCLE_TIMESTAMP_FIELDS:
        present = timestamps.get(field)
        if present is None:
            seen_missing = True
        elif seen_missing:
            raise InvalidLifecycleTransition(
                f"{field} is set while an earlier lifecycle timestamp is missing"
            )

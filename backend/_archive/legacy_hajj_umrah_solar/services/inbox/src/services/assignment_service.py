"""Round-robin assignment for new inbox conversations."""

from __future__ import annotations

from typing import Any, Optional
from uuid import UUID

from backend.libs.common.logging import get_logger

logger = get_logger(__name__)


async def resolve_inbox_assignee(
    cur: Any,
    tenant_id: str,
    *,
    preferred_user_id: Optional[UUID] = None,
) -> Optional[UUID]:
    """
    Pick an assignee for a new Team Inbox conversation.

    Uses the linked record owner when provided; otherwise the conversation
    stays unassigned until a solar workflow (round-robin) is added.
    """
    if preferred_user_id is not None:
        return preferred_user_id

    logger.debug(
        "inbox.assignment.no_round_robin tenant=%s — leaving conversation unassigned",
        tenant_id,
    )
    return None

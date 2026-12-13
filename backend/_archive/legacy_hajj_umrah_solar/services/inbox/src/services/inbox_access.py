"""Team Inbox visibility — same assignee RBAC as leads.

- Admin / SuperAdmin: all conversations
- sales_manager: chats assigned to self or their sales_users
- support_manager: chats assigned to self or their support_users
- sales_user / support_user (and other non-admin roles): chats assigned to self
"""

from __future__ import annotations

from typing import Any, List, Mapping, Optional, Sequence, Tuple
from uuid import UUID

from backend.libs.auth.visibility import (
    is_tenant_admin,
    resolve_visible_user_ids,
)

VisibilityClause = Tuple[str, List[Any]]


class InboxAccessDenied(Exception):
    """Caller cannot access the requested inbox conversation."""


async def resolve_inbox_assignee_ids(
    tenant_id: str,
    current_user: Mapping[str, Any],
) -> Optional[Sequence[UUID]]:
    """
    Assignee IDs this user may see.

    Delegates to the shared lead/chat visibility rule, so the inbox, the board
    and the reports scope conversations the same way. Returns ``None`` for
    unrestricted (admin); an empty sequence means no chats at all.
    """
    return await resolve_visible_user_ids(tenant_id, current_user)


def inbox_visibility_clause(
    assignee_ids: Optional[Sequence[UUID]],
    *,
    column: str = "assigned_user_id",
) -> VisibilityClause:
    """Raw-SQL predicate for inbox_conversations list/unread queries."""
    if assignee_ids is None:
        return "TRUE", []
    ids = list(assignee_ids)
    if not ids:
        return "FALSE", []
    placeholders = ", ".join(["%s"] * len(ids))
    return f"{column} IN ({placeholders})", list(ids)


def can_view_assigned_conversation(
    assignee_ids: Optional[Sequence[UUID]],
    assigned_user_id: Optional[UUID],
) -> bool:
    """True when the resolved scope may see this conversation."""
    if assignee_ids is None:
        return True
    if assigned_user_id is None:
        return False
    return assigned_user_id in set(assignee_ids)

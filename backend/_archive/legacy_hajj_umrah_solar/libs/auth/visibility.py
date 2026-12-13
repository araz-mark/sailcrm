"""Assignee-level visibility shared by contacts, inbox and analytics.

A tenant record belongs to the user stamped on it (``assigned_user_id`` on a
lead or a conversation). Who may read it follows one rule everywhere, so the
board, the chat list and the reports can never disagree about whose work a
person is allowed to see:

* **Admin / SuperAdmin** - every record of the tenant (``None`` below).
* **sales_manager** - own records plus those of the active ``sales_user``s that
  report to them.
* **support_manager** - own records plus those of the active ``support_user``s
  that report to them.
* **everyone else** (sales/support users, ticketing/booking users, accountant) -
  their own records only.

Reporting is read from both places the Team screen writes it: the denormalised
``users.manager_id`` column and the ``user_manager_assignments`` join table.

``resolve_visible_user_ids`` answers ``None`` for "unrestricted" and a tuple of
user ids otherwise, so a caller can bind the tuple straight into
``assigned_user_id = ANY(%s::uuid[])``. An empty tuple therefore means "nothing
visible", never "everything".
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Tuple
from uuid import UUID

from backend.libs.contracts.schemas.base import UserRole
from backend.libs.db.connection import get_db_connection

# Which agent role a manager is responsible for. A sales manager never sees the
# support team's work, and vice versa.
_MANAGER_AGENT_ROLES: dict[str, str] = {
    UserRole.SALES_MANAGER.value: UserRole.SALES_USER.value,
    UserRole.SUPPORT_MANAGER.value: UserRole.SUPPORT_USER.value,
}

_TENANT_WIDE_ROLES: frozenset[str] = frozenset(
    {UserRole.ADMIN.value, UserRole.SUPERADMIN.value}
)

_TEAM_MEMBER_IDS_SQL = """
    SELECT u.id
    FROM users u
    WHERE u.tenant_id = %s
      AND u.status = 'active'
      AND u.role::text = %s
      AND (
            u.manager_id = %s
            OR u.id IN (
                SELECT uma.agent_id
                FROM user_manager_assignments uma
                WHERE uma.tenant_id = %s
                  AND uma.manager_id = %s
            )
      )
"""


def role_value(role: Any) -> Optional[str]:
    """Normalise a role that may arrive as an enum, a label or ``None``."""
    if role is None:
        return None
    if hasattr(role, "value"):
        return str(role.value)
    text = str(role).strip()
    return text or None


def is_tenant_admin(role: Any) -> bool:
    """True when the role may view every record of the tenant."""
    return role_value(role) in _TENANT_WIDE_ROLES


def parse_user_id(user_id: Optional[str | UUID]) -> Optional[UUID]:
    """Read a user id off a JWT, treating a blank value as missing."""
    if user_id is None or str(user_id).strip() == "":
        return None
    return UUID(str(user_id))


async def _agents_reporting_to(
    tenant_id: str,
    manager_id: UUID,
    agent_role: str,
) -> list[UUID]:
    """Active agents of one role that report directly to *manager_id*."""
    async with get_db_connection(tenant_id) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                _TEAM_MEMBER_IDS_SQL,
                (tenant_id, agent_role, manager_id, tenant_id, manager_id),
            )
            rows = await cur.fetchall()
    return [row["id"] for row in rows]


async def resolve_visible_user_ids(
    tenant_id: str,
    current_user: Mapping[str, Any],
) -> Optional[Tuple[UUID, ...]]:
    """Assignee ids *current_user* may see, or ``None`` when unrestricted."""
    role = role_value(current_user.get("role"))
    user_id = parse_user_id(current_user.get("user_id"))

    if is_tenant_admin(role):
        return None
    if user_id is None:
        return ()

    agent_role = _MANAGER_AGENT_ROLES.get(role or "")
    if agent_role is None:
        return (user_id,)

    member_ids = await _agents_reporting_to(tenant_id, user_id, agent_role)
    # A manager works their own queue too, so their id is always in scope.
    return tuple(dict.fromkeys([*member_ids, user_id]))

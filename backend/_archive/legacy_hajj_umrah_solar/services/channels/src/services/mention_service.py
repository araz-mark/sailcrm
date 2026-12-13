"""Parse @role mentions and resolve active users for department pings."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.libs.contracts.schemas.base import UserRole

_MENTION_PATTERN = re.compile(r"(?<![\w@])@([a-z_]+)\b")

# Roles departments can be pinged with in #InternalChannels
MENTIONABLE_ROLES: tuple[str, ...] = (
    UserRole.TICKETING_USER.value,
    UserRole.BOOKING_USER.value,
    UserRole.ACCOUNTANT.value,
    UserRole.SALES_USER.value,
    UserRole.SUPPORT_USER.value,
    UserRole.SALES_MANAGER.value,
    UserRole.SUPPORT_MANAGER.value,
)

_ROLE_LABELS: dict[str, str] = {
    UserRole.TICKETING_USER.value: "Ticketing",
    UserRole.BOOKING_USER.value: "Booking",
    UserRole.ACCOUNTANT.value: "Accountant",
    UserRole.SALES_USER.value: "Sales",
    UserRole.SUPPORT_USER.value: "Support",
    UserRole.SALES_MANAGER.value: "Sales manager",
    UserRole.SUPPORT_MANAGER.value: "Support manager",
}


@dataclass(frozen=True)
class MentionResolution:
    """Parsed mentions and resolved user targets."""

    roles: list[str]
    user_ids: list[UUID]


class MentionService:
    """Role-mention parsing and user resolution for channel messages."""

    def __init__(self, db: AsyncSession, *, tenant_id: str) -> None:
        self.db = db
        self.tenant_id = tenant_id

    @staticmethod
    def mentionable_roles() -> list[tuple[str, str]]:
        """Return (role_value, label) pairs for autocomplete."""
        return [(role, _ROLE_LABELS.get(role, role)) for role in MENTIONABLE_ROLES]

    @staticmethod
    def parse_roles(body: str) -> list[str]:
        """Extract unique mentionable roles from message body."""
        found: list[str] = []
        seen: set[str] = set()
        for match in _MENTION_PATTERN.finditer(body):
            role = match.group(1)
            if role in MENTIONABLE_ROLES and role not in seen:
                seen.add(role)
                found.append(role)
        return found

    async def resolve_users_for_roles(
        self,
        roles: Sequence[str],
        *,
        exclude_user_id: UUID | None = None,
    ) -> list[UUID]:
        """Return active tenant users whose role is in ``roles``."""
        if not roles:
            return []

        stmt = text(
            """
            SELECT id
            FROM users
            WHERE tenant_id = :tenant_id
              AND status = 'active'
              AND role IN :roles
            """
        ).bindparams(bindparam("roles", expanding=True))
        result = await self.db.execute(
            stmt,
            {
                "tenant_id": self.tenant_id,
                "roles": list(roles),
            },
        )
        user_ids: list[UUID] = []
        for row in result.mappings().all():
            user_id = row["id"]
            if exclude_user_id is not None and user_id == exclude_user_id:
                continue
            user_ids.append(user_id)
        return user_ids

    async def resolve_from_body(
        self,
        body: str,
        *,
        exclude_user_id: UUID | None = None,
    ) -> MentionResolution:
        """Parse body mentions and resolve target user ids."""
        roles = self.parse_roles(body)
        user_ids = await self.resolve_users_for_roles(
            roles,
            exclude_user_id=exclude_user_id,
        )
        return MentionResolution(roles=roles, user_ids=user_ids)

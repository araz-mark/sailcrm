"""Business logic for internal channel threads and messages."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.libs.cache.lead_cache import get_lead_cache
from backend.libs.common.logging import get_logger
from backend.services.channels.src.api.schemas import (
    ChannelMessageResponse,
    ChannelResponse,
    CreateChannelMessageRequest,
    GetOrCreateChannelRequest,
    ListChannelMessagesResponse,
    MentionableRole,
    MentionablesResponse,
)
from backend.services.channels.src.base.exceptions import (
    ChannelNotFoundException,
    LeadNotFoundException,
    PackageOptionNotFoundException,
    ValidationException,
    WorkspaceNotFoundException,
)
from backend.services.channels.src.domain.models import Channel, ChannelMessage
from backend.services.channels.src.events.channel_events import (
    publish_channel_mention,
    publish_channel_message_created,
)
from backend.services.channels.src.services.mention_service import MentionService

logger = get_logger(__name__)


class ChannelService:
    """Orchestrates get-or-create channel threads and message history."""

    def __init__(
        self,
        db: AsyncSession,
        *,
        tenant_id: str,
        user_id: UUID,
    ) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.mentions = MentionService(db, tenant_id=tenant_id)

    def _channel_to_response(self, channel: Channel) -> ChannelResponse:
        return ChannelResponse.model_validate(channel)

    def _message_to_response(self, message: ChannelMessage) -> ChannelMessageResponse:
        return ChannelMessageResponse(
            id=message.id,
            tenant_id=message.tenant_id,
            channel_id=message.channel_id,
            lead_id=message.lead_id,
            workspace_id=message.workspace_id,
            author_user_id=message.author_user_id,
            body=message.body,
            package_option_id=message.package_option_id,
            mentioned_roles=list(message.mentioned_roles or []),
            mentioned_user_ids=list(message.mentioned_user_ids or []),
            created_at=message.created_at,
        )

    async def _ensure_lead_exists(self, lead_id: UUID) -> None:
        result = await self.db.execute(
            text(
                """
                SELECT 1
                FROM leads
                WHERE id = :lead_id AND tenant_id = :tenant_id
                LIMIT 1
                """
            ),
            {"lead_id": lead_id, "tenant_id": self.tenant_id},
        )
        if result.first() is None:
            raise LeadNotFoundException(f"Lead {lead_id} not found")

    async def _validate_workspace(
        self,
        workspace_id: UUID,
        *,
        lead_id: UUID,
    ) -> None:
        result = await self.db.execute(
            text(
                """
                SELECT 1
                FROM package_workspaces
                WHERE id = :workspace_id
                  AND tenant_id = :tenant_id
                  AND lead_id = :lead_id
                LIMIT 1
                """
            ),
            {
                "workspace_id": workspace_id,
                "tenant_id": self.tenant_id,
                "lead_id": lead_id,
            },
        )
        if result.first() is None:
            raise WorkspaceNotFoundException(
                f"Workspace {workspace_id} not found for lead {lead_id}"
            )

    async def _validate_package_option(
        self,
        package_option_id: UUID,
        *,
        workspace_id: Optional[UUID],
    ) -> UUID:
        """Validate option exists; return its workspace_id."""
        result = await self.db.execute(
            text(
                """
                SELECT workspace_id
                FROM package_options
                WHERE id = :package_option_id
                  AND tenant_id = :tenant_id
                LIMIT 1
                """
            ),
            {
                "package_option_id": package_option_id,
                "tenant_id": self.tenant_id,
            },
        )
        row = result.mappings().first()
        if row is None:
            raise PackageOptionNotFoundException(
                f"Package option {package_option_id} not found"
            )
        option_workspace_id: UUID = row["workspace_id"]
        if workspace_id is not None and option_workspace_id != workspace_id:
            raise ValidationException(
                "package_option_id does not belong to the provided workspace_id"
            )
        return option_workspace_id

    async def _get_channel_by_lead(self, lead_id: UUID) -> Optional[Channel]:
        result = await self.db.execute(
            select(Channel).where(
                Channel.tenant_id == self.tenant_id,
                Channel.lead_id == lead_id,
            )
        )
        return result.scalar_one_or_none()

    async def _get_channel_for_tenant(self, channel_id: UUID) -> Channel:
        result = await self.db.execute(
            select(Channel).where(
                Channel.id == channel_id,
                Channel.tenant_id == self.tenant_id,
            )
        )
        channel = result.scalar_one_or_none()
        if channel is None:
            raise ChannelNotFoundException(f"Channel {channel_id} not found")
        return channel

    async def get_or_create_channel(
        self,
        lead_id: UUID,
        payload: Optional[GetOrCreateChannelRequest] = None,
    ) -> ChannelResponse:
        """Return the unique lead channel, creating it when missing."""
        await self._ensure_lead_exists(lead_id)

        workspace_id = payload.workspace_id if payload is not None else None
        package_option_id = payload.package_option_id if payload is not None else None

        if package_option_id is not None:
            option_workspace_id = await self._validate_package_option(
                package_option_id,
                workspace_id=workspace_id,
            )
            if workspace_id is None:
                workspace_id = option_workspace_id

        if workspace_id is not None:
            await self._validate_workspace(workspace_id, lead_id=lead_id)

        existing = await self._get_channel_by_lead(lead_id)
        if existing is not None:
            changed = False
            if workspace_id is not None and existing.workspace_id != workspace_id:
                existing.workspace_id = workspace_id
                changed = True
            if (
                package_option_id is not None
                and existing.package_option_id != package_option_id
            ):
                existing.package_option_id = package_option_id
                changed = True
            if changed:
                existing.updated_by = self.user_id
                await self.db.commit()
                await self.db.refresh(existing)
            return self._channel_to_response(existing)

        channel = Channel(
            tenant_id=self.tenant_id,
            lead_id=lead_id,
            workspace_id=workspace_id,
            package_option_id=package_option_id,
            name="#InternalChannels",
            created_by=self.user_id,
            updated_by=self.user_id,
        )
        self.db.add(channel)
        try:
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            raced = await self._get_channel_by_lead(lead_id)
            if raced is None:
                raise
            return self._channel_to_response(raced)

        await self.db.refresh(channel)
        return self._channel_to_response(channel)

    async def get_channel(self, channel_id: UUID) -> ChannelResponse:
        """Fetch a channel by id for the current tenant."""
        channel = await self._get_channel_for_tenant(channel_id)
        return self._channel_to_response(channel)

    async def list_messages(
        self,
        channel_id: UUID,
        *,
        page: int = 1,
        page_size: int = 50,
        before: Optional[datetime] = None,
    ) -> ListChannelMessagesResponse:
        """List messages for a channel.

        Default load is the last 30 days (cached when the lead is eligible).
        Pass ``before`` to page older messages from Postgres only.
        """
        if page < 1:
            raise ValidationException("page must be >= 1")
        if page_size < 1 or page_size > 100:
            raise ValidationException("page_size must be between 1 and 100")

        channel = await self._get_channel_for_tenant(channel_id)
        cache = get_lead_cache()
        window_start = datetime.now(timezone.utc) - timedelta(days=cache.message_window_days)

        if before is None:
            cached = await cache.get_channel_recent(self.tenant_id, channel_id)
            if cached is not None:
                return ListChannelMessagesResponse.model_validate(cached)

            count_result = await self.db.execute(
                select(func.count())
                .select_from(ChannelMessage)
                .where(
                    ChannelMessage.tenant_id == self.tenant_id,
                    ChannelMessage.channel_id == channel_id,
                )
            )
            total = int(count_result.scalar_one())
            older_count_result = await self.db.execute(
                select(func.count())
                .select_from(ChannelMessage)
                .where(
                    ChannelMessage.tenant_id == self.tenant_id,
                    ChannelMessage.channel_id == channel_id,
                    ChannelMessage.created_at < window_start,
                )
            )
            older_count = int(older_count_result.scalar_one())

            result = await self.db.execute(
                select(ChannelMessage)
                .where(
                    ChannelMessage.tenant_id == self.tenant_id,
                    ChannelMessage.channel_id == channel_id,
                    ChannelMessage.created_at >= window_start,
                )
                .order_by(ChannelMessage.created_at.asc(), ChannelMessage.id.asc())
                .limit(cache.max_cached_messages)
            )
            messages = list(result.scalars().all())
            payload = ListChannelMessagesResponse(
                items=[self._message_to_response(item) for item in messages],
                total=total,
                page=1,
                page_size=page_size,
                has_more=older_count > 0,
            )
            eligibility = await cache.load_eligibility(self.tenant_id, channel.lead_id)
            if eligibility is not None and eligibility.is_eligible(cache.max_lead_age_days):
                await cache.set_channel_recent(
                    self.tenant_id,
                    channel_id,
                    channel.lead_id,
                    payload.model_dump(mode="json"),
                )
            return payload

        before_utc = before if before.tzinfo else before.replace(tzinfo=timezone.utc)
        count_result = await self.db.execute(
            select(func.count())
            .select_from(ChannelMessage)
            .where(
                ChannelMessage.tenant_id == self.tenant_id,
                ChannelMessage.channel_id == channel_id,
            )
        )
        total = int(count_result.scalar_one())
        result = await self.db.execute(
            select(ChannelMessage)
            .where(
                ChannelMessage.tenant_id == self.tenant_id,
                ChannelMessage.channel_id == channel_id,
                ChannelMessage.created_at < before_utc,
            )
            .order_by(ChannelMessage.created_at.desc(), ChannelMessage.id.desc())
            .limit(page_size)
        )
        messages = list(reversed(list(result.scalars().all())))
        older_exist = False
        if messages:
            oldest = messages[0].created_at
            older_result = await self.db.execute(
                select(func.count())
                .select_from(ChannelMessage)
                .where(
                    ChannelMessage.tenant_id == self.tenant_id,
                    ChannelMessage.channel_id == channel_id,
                    ChannelMessage.created_at < oldest,
                )
            )
            older_exist = int(older_result.scalar_one()) > 0
        return ListChannelMessagesResponse(
            items=[self._message_to_response(item) for item in messages],
            total=total,
            page=page,
            page_size=page_size,
            has_more=older_exist,
        )

    async def send_message(
        self,
        channel_id: UUID,
        payload: CreateChannelMessageRequest,
    ) -> ChannelMessageResponse:
        """Persist a message, resolve mentions, and publish realtime events."""
        channel = await self._get_channel_for_tenant(channel_id)

        package_option_id = payload.package_option_id
        workspace_id = channel.workspace_id

        if package_option_id is not None:
            option_workspace_id = await self._validate_package_option(
                package_option_id,
                workspace_id=workspace_id,
            )
            if workspace_id is None:
                workspace_id = option_workspace_id

        resolution = await self.mentions.resolve_from_body(
            payload.body,
            exclude_user_id=self.user_id,
        )

        now = datetime.now(timezone.utc)
        message = ChannelMessage(
            tenant_id=self.tenant_id,
            channel_id=channel.id,
            lead_id=channel.lead_id,
            workspace_id=workspace_id,
            author_user_id=self.user_id,
            body=payload.body,
            package_option_id=package_option_id,
            mentioned_roles=resolution.roles,
            mentioned_user_ids=resolution.user_ids,
            created_at=now,
        )
        self.db.add(message)

        channel.last_message_at = now
        channel.updated_by = self.user_id
        if workspace_id is not None:
            channel.workspace_id = workspace_id
        if package_option_id is not None:
            channel.package_option_id = package_option_id

        await self.db.commit()
        await self.db.refresh(message)

        response = self._message_to_response(message)

        try:
            await publish_channel_message_created(self.tenant_id, response)
            for target_user_id in response.mentioned_user_ids:
                await publish_channel_mention(
                    self.tenant_id,
                    response,
                    target_user_id=target_user_id,
                )
        except Exception as exc:
            logger.warning(
                "Channel realtime publish failed channel_id=%s: %s",
                channel_id,
                exc,
                exc_info=True,
            )

        await get_lead_cache().invalidate_channel(
            self.tenant_id,
            channel_id,
            lead_id=channel.lead_id,
        )
        return response

    def list_mentionables(self) -> MentionablesResponse:
        """Return roles available for @mentions."""
        return MentionablesResponse(
            roles=[
                MentionableRole(role=role, label=label)
                for role, label in self.mentions.mentionable_roles()
            ]
        )

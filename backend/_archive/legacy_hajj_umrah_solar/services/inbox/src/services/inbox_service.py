"""CRM-facing Team Inbox orchestration (list / thread / send / read)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping, Optional
from uuid import UUID

from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.inbox.src.events.inbox_events import (
    publish_inbox_conversation_upserted,
    publish_inbox_message_created,
)
from backend.services.inbox.src.services.conversation_service import (
    get_conversation_service,
)
from backend.services.inbox.src.services.inbox_access import (
    InboxAccessDenied,
    can_view_assigned_conversation,
    inbox_visibility_clause,
    resolve_inbox_assignee_ids,
)

logger = get_logger(__name__)


def _row(mapping: Mapping[str, Any]) -> dict[str, Any]:
    return dict(mapping)


def _session_window(expires_at: Optional[datetime]) -> dict[str, Any]:
    if expires_at is None:
        return {"open": False, "expires_at": None}
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return {
        "open": expires_at > datetime.now(timezone.utc),
        "expires_at": expires_at,
    }


def _parse_meta(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return {}
    return {}


class InboxService:
    """Authenticated agent APIs for the omnichannel Team Inbox."""

    def __init__(self) -> None:
        self.conversations = get_conversation_service()

    async def _whatsapp_connected(self, conn: Any, tenant_id: str) -> bool:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT 1 FROM whatsapp_configs
                WHERE tenant_id = %s
                LIMIT 1
                """,
                (tenant_id,),
            )
            return await cur.fetchone() is not None

    def _map_conversation(
        self,
        row: Mapping[str, Any],
        *,
        channel_connected: bool,
    ) -> dict[str, Any]:
        expires = row.get("session_window_expires_at")
        return {
            "id": row["id"],
            "channel": row["channel"],
            "customer_display_name": row.get("customer_display_name"),
            "customer_handle": row.get("customer_handle"),
            "customer_avatar_url": row.get("customer_avatar_url"),
            "lead_id": row.get("lead_id"),
            "assigned_user_id": row.get("assigned_user_id"),
            "status": row.get("status") or "open",
            "is_starred": bool(row.get("is_starred")),
            "unread_count": int(row.get("unread_count") or 0),
            "last_message_at": row.get("last_message_at"),
            "last_message_preview": row.get("last_message_preview"),
            "session_window": _session_window(expires),
            "channel_connected": channel_connected,
            "page_name": None,
            "external_thread_key": row.get("external_thread_key"),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
        }

    def _map_message(self, row: Mapping[str, Any]) -> dict[str, Any]:
        meta = _parse_meta(row.get("metadata_json"))
        return {
            "id": row["id"],
            "conversation_id": row["conversation_id"],
            "channel": row["channel"],
            "lead_id": row.get("lead_id"),
            "direction": row["direction"],
            "message_type": row.get("message_type") or "text",
            "sender_type": row.get("sender_type") or "customer",
            "sender_user_id": row.get("sender_user_id"),
            "content": row.get("content") or "",
            "external_id": row.get("external_id"),
            "status": row.get("status") or "received",
            "metadata_json": meta,
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
        }

    def _assigned_uuid(self, value: Any) -> Optional[UUID]:
        if value is None:
            return None
        return UUID(str(value))

    async def _assert_can_access(
        self,
        *,
        tenant_id: str,
        current_user: Mapping[str, Any],
        assigned_user_id: Any,
    ) -> None:
        assignee_ids = await resolve_inbox_assignee_ids(tenant_id, current_user)
        if not can_view_assigned_conversation(
            assignee_ids, self._assigned_uuid(assigned_user_id)
        ):
            raise InboxAccessDenied()

    async def list_conversations(
        self,
        *,
        tenant_id: str,
        current_user: Mapping[str, Any],
        tab: str = "unread",
        channel: Optional[str] = None,
        assigned_to: str = "all",
        days: int = 10,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List Team Inbox conversations (lazy-backfills WhatsApp last N days)."""
        assignee_ids = await resolve_inbox_assignee_ids(tenant_id, current_user)
        vis_sql, vis_params = inbox_visibility_clause(
            assignee_ids, column="c.assigned_user_id"
        )
        unread_vis_sql, unread_vis_params = inbox_visibility_clause(
            assignee_ids, column="assigned_user_id"
        )

        async with get_db_connection(tenant_id) as conn:
            try:
                await self.conversations.backfill_recent_whatsapp_conversations(
                    conn, tenant_id, days=days
                )
                await conn.commit()
            except Exception:
                logger.exception(
                    "inbox.backfill.conversations_failed tenant=%s", tenant_id
                )
                await conn.rollback()

            wa_connected = await self._whatsapp_connected(conn, tenant_id)

            clauses = [
                "c.tenant_id = %s",
                "c.last_message_at IS NOT NULL",
                "c.last_message_at >= NOW() - (%s || ' days')::interval",
            ]
            params: list[Any] = [tenant_id, str(days)]

            if channel and channel != "all":
                clauses.append("c.channel = %s")
                params.append(channel)

            clauses.append(f"({vis_sql})")
            params.extend(vis_params)

            assigned_norm = (assigned_to or "all").strip().lower()
            if assigned_norm == "me":
                me_id = current_user.get("user_id")
                if me_id:
                    clauses.append("c.assigned_user_id = %s")
                    params.append(UUID(str(me_id)))
            elif assigned_norm and assigned_norm != "all":
                clauses.append("c.assigned_user_id = %s")
                params.append(UUID(assigned_to))

            tab_norm = (tab or "unread").lower()
            if tab_norm == "unread":
                clauses.append("c.unread_count > 0")
            elif tab_norm == "starred":
                clauses.append("c.is_starred = true")
            elif tab_norm == "all":
                clauses.append("c.status IN ('open', 'pending')")
            # recent / default: no extra status filter beyond activity window

            where_sql = " AND ".join(clauses)
            async with conn.cursor() as cur:
                await cur.execute(
                    f"""
                    SELECT c.*
                    FROM inbox_conversations c
                    WHERE {where_sql}
                    ORDER BY c.last_message_at DESC NULLS LAST
                    LIMIT %s
                    """,
                    (*params, limit),
                )
                rows = await cur.fetchall()

                await cur.execute(
                    f"""
                    SELECT COALESCE(SUM(unread_count), 0) AS total
                    FROM inbox_conversations
                    WHERE tenant_id = %s
                      AND unread_count > 0
                      AND ({unread_vis_sql})
                    """,
                    (tenant_id, *unread_vis_params),
                )
                total_row = await cur.fetchone()
                unread_total = int(
                    (total_row["total"] if isinstance(total_row, Mapping) else total_row[0])
                    or 0
                )

            items = [
                self._map_conversation(
                    _row(r),
                    channel_connected=(
                        wa_connected if r["channel"] == "whatsapp" else False
                    ),
                )
                for r in rows
            ]
            return {
                "items": items,
                "next_cursor": None,
                "unread_total": unread_total,
            }

    async def get_conversation(
        self,
        *,
        tenant_id: str,
        conversation_id: UUID,
        current_user: Optional[Mapping[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        async with get_db_connection(tenant_id) as conn:
            wa_connected = await self._whatsapp_connected(conn, tenant_id)
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT * FROM inbox_conversations
                    WHERE id = %s AND tenant_id = %s
                    LIMIT 1
                    """,
                    (conversation_id, tenant_id),
                )
                row = await cur.fetchone()
            if not row:
                return None
            mapped = self._map_conversation(
                _row(row),
                channel_connected=(
                    wa_connected if row["channel"] == "whatsapp" else False
                ),
            )
            if current_user is not None:
                try:
                    await self._assert_can_access(
                        tenant_id=tenant_id,
                        current_user=current_user,
                        assigned_user_id=mapped.get("assigned_user_id"),
                    )
                except InboxAccessDenied:
                    return None
            return mapped

    async def list_messages(
        self,
        *,
        tenant_id: str,
        conversation_id: UUID,
        before: Optional[datetime] = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        async with get_db_connection(tenant_id) as conn:
            try:
                await self.conversations.backfill_messages_for_conversation(
                    conn, tenant_id, conversation_id, days=30
                )
                await conn.commit()
            except Exception:
                logger.exception(
                    "inbox.backfill.messages_failed tenant=%s conv=%s",
                    tenant_id,
                    conversation_id,
                )
                await conn.rollback()

            async with conn.cursor() as cur:
                if before is not None:
                    await cur.execute(
                        """
                        SELECT * FROM inbox_messages
                        WHERE tenant_id = %s
                          AND conversation_id = %s
                          AND created_at < %s
                        ORDER BY created_at DESC, id DESC
                        LIMIT %s
                        """,
                        (tenant_id, conversation_id, before, limit),
                    )
                else:
                    await cur.execute(
                        """
                        SELECT * FROM inbox_messages
                        WHERE tenant_id = %s
                          AND conversation_id = %s
                        ORDER BY created_at DESC, id DESC
                        LIMIT %s
                        """,
                        (tenant_id, conversation_id, limit),
                    )
                rows = await cur.fetchall()

            # Return chronological (oldest → newest) for the UI
            items = [self._map_message(_row(r)) for r in reversed(list(rows))]
            has_older = len(rows) >= limit
            return {"items": items, "has_older": has_older}

    async def mark_read(
        self,
        *,
        tenant_id: str,
        conversation_id: UUID,
        current_user: Mapping[str, Any],
    ) -> None:
        detail = await self.get_conversation(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            current_user=current_user,
        )
        if detail is None:
            return
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE inbox_conversations
                    SET unread_count = 0, updated_at = NOW()
                    WHERE id = %s AND tenant_id = %s AND unread_count <> 0
                    RETURNING *
                    """,
                    (conversation_id, tenant_id),
                )
                row = await cur.fetchone()
                await conn.commit()
            if not row:
                return
            wa_connected = await self._whatsapp_connected(conn, tenant_id)
            mapped = self._map_conversation(
                _row(row),
                channel_connected=(
                    wa_connected if row["channel"] == "whatsapp" else False
                ),
            )
            try:
                await publish_inbox_conversation_upserted(
                    tenant_id,
                    mapped,
                    target_user_id=(
                        str(mapped["assigned_user_id"])
                        if mapped.get("assigned_user_id")
                        else None
                    ),
                    reason="read",
                )
            except Exception:
                logger.exception("inbox.events.conversation_read_failed")

    async def patch_conversation(
        self,
        *,
        tenant_id: str,
        conversation_id: UUID,
        is_starred: Optional[bool] = None,
        status: Optional[str] = None,
        assigned_user_id: Optional[UUID] = None,
        is_bot_active: Optional[bool] = None,
        clear_assignee: bool = False,
        current_user: Optional[Mapping[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        existing = await self.get_conversation(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            current_user=current_user,
        )
        if existing is None:
            return None
        previous_assignee = self._assigned_uuid(existing.get("assigned_user_id"))
        sets: list[str] = ["updated_at = NOW()"]
        params: list[Any] = []
        if is_starred is not None:
            sets.append("is_starred = %s")
            params.append(is_starred)
        if status is not None:
            sets.append("status = %s")
            params.append(status)
        if clear_assignee:
            sets.append("assigned_user_id = NULL")
        elif assigned_user_id is not None:
            sets.append("assigned_user_id = %s")
            params.append(assigned_user_id)
        if is_bot_active is not None:
            sets.append("is_bot_active = %s")
            params.append(is_bot_active)

        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"""
                    UPDATE inbox_conversations
                    SET {", ".join(sets)}
                    WHERE id = %s AND tenant_id = %s
                    RETURNING *
                    """,
                    (*params, conversation_id, tenant_id),
                )
                row = await cur.fetchone()
                await conn.commit()
            if not row:
                return None
            wa_connected = await self._whatsapp_connected(conn, tenant_id)
            mapped = self._map_conversation(
                _row(row),
                channel_connected=wa_connected if row["channel"] == "whatsapp" else False,
            )
            next_assignee = self._assigned_uuid(mapped.get("assigned_user_id"))
            reason = (
                "assigned"
                if assigned_user_id is not None and next_assignee != previous_assignee
                else "updated"
            )
            try:
                await publish_inbox_conversation_upserted(
                    tenant_id,
                    mapped,
                    target_user_id=(
                        str(mapped["assigned_user_id"])
                        if mapped.get("assigned_user_id")
                        else None
                    ),
                    reason=reason,
                )
            except Exception:
                logger.exception("inbox.events.conversation_upsert_failed")
            return mapped

    async def send_message(
        self,
        *,
        tenant_id: str,
        user_id: UUID,
        conversation_id: UUID,
        content: str,
        message_type: str = "text",
        media_url: Optional[str] = None,
        filename: Optional[str] = None,
        caption: Optional[str] = None,
        current_user: Optional[Mapping[str, Any]] = None,
    ) -> dict[str, Any]:
        """
        Send via channel adapter. WhatsApp reuses WhatsAppService.send_message
        (writes whatsapp_* + dual-writes inbox_*).
        """
        detail = await self.get_conversation(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            current_user=current_user,
        )
        if detail is None:
            raise ValueError("Conversation not found")

        channel = detail["channel"]
        if channel != "whatsapp":
            raise ValueError(
                f"Sending on {channel} is not enabled yet. Connect the channel first."
            )

        if not detail.get("channel_connected"):
            raise ValueError("WhatsApp is not connected for this tenant.")

        window = detail.get("session_window") or {}
        if not window.get("open") and not media_url:
            # Allow templates later; free-form text blocked outside window
            raise ValueError(
                "Customer care window is closed. Free-form WhatsApp replies are unavailable."
            )

        phone = detail.get("external_thread_key")
        if not phone:
            raise ValueError("Conversation has no WhatsApp phone thread key.")

        from backend.libs.contracts.models.whatsAppMessage import (
            MessageType,
            SenderType,
        )
        from backend.services.whatsapp.src.services.whatsapp_service import (
            WhatsAppService,
        )

        type_map = {
            "text": MessageType.TEXT,
            "image": MessageType.IMAGE,
            "document": MessageType.DOCUMENT,
            "file": MessageType.DOCUMENT,
            "audio": MessageType.AUDIO,
            "video": MessageType.VIDEO,
            "template": MessageType.TEMPLATE,
        }
        wa_type = type_map.get((message_type or "text").lower(), MessageType.TEXT)

        # An attachment's filename is authoritative: the same "file" request can
        # carry a PDF, a spreadsheet or a photo, and WhatsApp needs the exact type.
        if media_url:
            from backend.services.whatsapp.src.utils.chat_media import (
                attachment_message_type,
            )

            attachment_kinds = {
                "image": MessageType.IMAGE,
                "document": MessageType.DOCUMENT,
                "audio": MessageType.AUDIO,
            }
            derived = attachment_message_type(filename) if filename else None
            if derived:
                wa_type = attachment_kinds.get(derived, wa_type)
            elif wa_type == MessageType.TEXT:
                wa_type = MessageType.DOCUMENT

        wa_service = WhatsAppService()
        saved = await wa_service.send_message(
            tenant_id=tenant_id,
            customer_phone=str(phone),
            content=content,
            lead_id=detail.get("lead_id"),
            sender_type=SenderType.AGENT,
            sender_id=user_id,
            message_type=wa_type,
            media_url=media_url,
            caption=caption,
            filename=filename,
        )

        # Dual-write runs inside send_message; re-read inbox row
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT * FROM inbox_messages
                    WHERE tenant_id = %s AND id = %s
                    LIMIT 1
                    """,
                    (tenant_id, saved.id),
                )
                row = await cur.fetchone()
            if row:
                mapped = self._map_message(_row(row))
            else:
                fallback_meta: dict[str, Any] = {}
                if media_url:
                    fallback_meta["media_url"] = media_url
                if filename:
                    fallback_meta["filename"] = filename
                mapped = {
                    "id": saved.id,
                    "conversation_id": conversation_id,
                    "channel": "whatsapp",
                    "lead_id": saved.lead_id,
                    "direction": "outbound",
                    "message_type": wa_type.value,
                    "sender_type": "agent",
                    "sender_user_id": user_id,
                    "content": content or caption or "",
                    "external_id": saved.external_id,
                    "status": saved.status or "sent",
                    "metadata_json": fallback_meta,
                    "created_at": saved.created_at,
                    "updated_at": getattr(saved, "updated_at", None),
                }

        try:
            await publish_inbox_message_created(
                tenant_id,
                conversation_id=conversation_id,
                message=mapped,
                target_user_id=str(detail["assigned_user_id"])
                if detail.get("assigned_user_id")
                else None,
                conversation_name=(
                    detail.get("customer_display_name")
                    or detail.get("customer_handle")
                ),
            )
        except Exception:
            logger.exception("inbox.events.message_created_failed")

        return mapped

    async def list_channels(self, *, tenant_id: str) -> list[dict[str, Any]]:
        """Connection status for WhatsApp (+ placeholders for Messenger/IG)."""
        async with get_db_connection(tenant_id) as conn:
            wa = await self._whatsapp_connected(conn, tenant_id)
            channels = [
                {
                    "channel": "whatsapp",
                    "status": "connected" if wa else "disconnected",
                    "page_name": None,
                    "page_id": None,
                    "ig_username": None,
                    "connected_at": None,
                },
                {
                    "channel": "messenger",
                    "status": "disconnected",
                    "page_name": None,
                    "page_id": None,
                    "ig_username": None,
                    "connected_at": None,
                },
                {
                    "channel": "instagram",
                    "status": "disconnected",
                    "page_name": None,
                    "page_id": None,
                    "ig_username": None,
                    "connected_at": None,
                },
            ]
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT channel, status, page_name, page_id, ig_username, connected_at
                    FROM channel_accounts
                    WHERE tenant_id = %s
                    """,
                    (tenant_id,),
                )
                for row in await cur.fetchall():
                    ch = row["channel"]
                    for item in channels:
                        if item["channel"] == ch:
                            item.update(
                                {
                                    "status": row["status"],
                                    "page_name": row.get("page_name"),
                                    "page_id": row.get("page_id"),
                                    "ig_username": row.get("ig_username"),
                                    "connected_at": row.get("connected_at"),
                                }
                            )
            return channels


_inbox_service: Optional[InboxService] = None


def get_inbox_service() -> InboxService:
    """Return process-wide InboxService singleton."""
    global _inbox_service
    if _inbox_service is None:
        _inbox_service = InboxService()
    return _inbox_service

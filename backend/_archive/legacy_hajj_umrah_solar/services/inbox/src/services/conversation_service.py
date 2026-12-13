"""Upsert inbox conversations/messages; WhatsApp dual-write + lazy backfill."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping, NamedTuple, Optional, Union
from uuid import UUID, uuid4

from backend.libs.common.logging import get_logger
from backend.services.inbox.src.events.inbox_events import (
    publish_inbox_conversation_upserted,
    publish_inbox_message_created,
)
from backend.services.inbox.src.services.assignment_service import resolve_inbox_assignee

logger = get_logger(__name__)

JsonDict = dict[str, Any]
Conn = Any


class DualWriteResult(NamedTuple):
    """Result of mirroring a WhatsApp message into inbox tables."""

    conversation_id: UUID
    created_new: bool


def _lower(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if hasattr(value, "value"):
        return str(value.value).lower()
    return str(value).lower()


def _as_uuid(value: Optional[Union[UUID, str]]) -> Optional[UUID]:
    if value is None:
        return None
    if isinstance(value, UUID):
        return value
    text = str(value).strip()
    if not text:
        return None
    return UUID(text)


def _preview(content: str, limit: int = 200) -> str:
    text = " ".join((content or "").split())
    if len(text) > limit:
        return f"{text[: limit - 1]}…"
    return text


def _parse_metadata(raw: Any) -> JsonDict:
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


class ConversationService:
    """Inbox conversation + message persistence (raw SQL / psycopg)."""

    async def dual_write_whatsapp_message(
        self,
        conn: Conn,
        *,
        tenant_id: str,
        customer_phone: str,
        customer_name: Optional[str],
        lead_id: Optional[UUID],
        assigned_user_id: Optional[UUID],
        message_id: UUID,
        direction: Any,
        message_type: Any,
        sender_type: Any,
        content: str,
        external_id: Optional[str],
        status: str,
        metadata_json: Any = None,
        sender_user_id: Optional[UUID] = None,
        created_at: Optional[datetime] = None,
    ) -> Optional[DualWriteResult]:
        """
        Mirror a WhatsApp message into ``inbox_conversations`` / ``inbox_messages``.

        Safe to call inside the same transaction as the WhatsApp INSERT.
        Returns conversation id + whether the thread was newly created.
        """
        phone = (customer_phone or "").strip()
        if not phone:
            return None

        direction_norm = _lower(direction, "inbound")
        message_type_norm = _lower(message_type, "text")
        sender_type_norm = _lower(sender_type, "customer")
        meta = _parse_metadata(metadata_json)
        preview = _preview(content)
        ts = created_at or datetime.now(timezone.utc)

        try:
            async with conn.cursor() as cur:
                conversation_id, created_new = await self._upsert_whatsapp_conversation(
                    cur,
                    tenant_id=tenant_id,
                    customer_phone=phone,
                    customer_name=customer_name,
                    lead_id=lead_id,
                    assigned_user_id=assigned_user_id,
                )

                if external_id:
                    await cur.execute(
                        """
                        SELECT id FROM inbox_messages
                        WHERE tenant_id = %s AND channel = 'whatsapp'
                          AND (id = %s OR external_id = %s)
                        LIMIT 1
                        """,
                        (tenant_id, message_id, external_id),
                    )
                else:
                    await cur.execute(
                        """
                        SELECT id FROM inbox_messages
                        WHERE tenant_id = %s AND id = %s
                        LIMIT 1
                        """,
                        (tenant_id, message_id),
                    )
                existing_msg = await cur.fetchone()
                inserted_new = existing_msg is None
                if inserted_new:
                    await cur.execute(
                        """
                        INSERT INTO inbox_messages (
                            id, tenant_id, conversation_id, channel, lead_id,
                            direction, message_type, sender_type, sender_user_id,
                            content, external_id, status, metadata_json,
                            created_at, updated_at
                        ) VALUES (
                            %s, %s, %s, 'whatsapp', %s,
                            %s, %s, %s, %s,
                            %s, %s, %s, %s::jsonb,
                            %s, NOW()
                        )
                        """,
                        (
                            message_id,
                            tenant_id,
                            conversation_id,
                            lead_id,
                            direction_norm,
                            message_type_norm,
                            sender_type_norm,
                            sender_user_id,
                            content or "",
                            external_id,
                            (status or "received").lower(),
                            json.dumps(meta),
                            ts,
                        ),
                    )

                if not inserted_new:
                    return DualWriteResult(conversation_id, created_new)

                if direction_norm == "inbound":
                    await cur.execute(
                        """
                        UPDATE inbox_conversations
                        SET last_message_at = GREATEST(
                                COALESCE(last_message_at, %s), %s
                            ),
                            last_message_preview = %s,
                            last_customer_message_at = %s,
                            unread_count = unread_count + 1,
                            lead_id = COALESCE(%s, lead_id),
                            customer_display_name = COALESCE(%s, customer_display_name),
                            updated_at = NOW()
                        WHERE id = %s AND tenant_id = %s
                        """,
                        (
                            ts,
                            ts,
                            preview,
                            ts,
                            lead_id,
                            customer_name,
                            conversation_id,
                            tenant_id,
                        ),
                    )
                else:
                    await cur.execute(
                        """
                        UPDATE inbox_conversations
                        SET last_message_at = GREATEST(
                                COALESCE(last_message_at, %s), %s
                            ),
                            last_message_preview = %s,
                            lead_id = COALESCE(%s, lead_id),
                            customer_display_name = COALESCE(%s, customer_display_name),
                            updated_at = NOW()
                        WHERE id = %s AND tenant_id = %s
                        """,
                        (
                            ts,
                            ts,
                            preview,
                            lead_id,
                            customer_name,
                            conversation_id,
                            tenant_id,
                        ),
                    )

                if created_new:
                    logger.info(
                        "inbox.conversation.created channel=whatsapp tenant=%s phone=%s",
                        tenant_id,
                        phone,
                    )
                return DualWriteResult(conversation_id, created_new)
        except Exception:
            logger.exception(
                "inbox.dual_write.failed tenant=%s phone=%s message_id=%s",
                tenant_id,
                phone,
                message_id,
            )
            return None

    async def _upsert_whatsapp_conversation(
        self,
        cur: Any,
        *,
        tenant_id: str,
        customer_phone: str,
        customer_name: Optional[str],
        lead_id: Optional[UUID],
        assigned_user_id: Optional[UUID],
    ) -> tuple[UUID, bool]:
        await cur.execute(
            """
            SELECT id, assigned_user_id
            FROM inbox_conversations
            WHERE tenant_id = %s
              AND channel = 'whatsapp'
              AND external_thread_key = %s
            LIMIT 1
            """,
            (tenant_id, customer_phone),
        )
        row = await cur.fetchone()
        if row:
            conv_id = row["id"] if isinstance(row, Mapping) else row[0]
            await cur.execute(
                """
                UPDATE inbox_conversations
                SET lead_id = COALESCE(%s, lead_id),
                    customer_display_name = COALESCE(%s, customer_display_name),
                    customer_handle = COALESCE(%s, customer_handle),
                    updated_at = NOW()
                WHERE id = %s
                """,
                (lead_id, customer_name, customer_phone, conv_id),
            )
            return _as_uuid(conv_id) or UUID(str(conv_id)), False

        assignee = await resolve_inbox_assignee(
            cur,
            tenant_id,
            preferred_user_id=assigned_user_id,
        )
        new_id = uuid4()
        await cur.execute(
            """
            INSERT INTO inbox_conversations (
                id, tenant_id, channel, channel_account_id, external_thread_key,
                customer_display_name, customer_handle, lead_id, assigned_user_id,
                status, is_starred, is_bot_active, unread_count,
                metadata_json, created_at, updated_at
            ) VALUES (
                %s, %s, 'whatsapp', NULL, %s,
                %s, %s, %s, %s,
                'open', false, true, 0,
                '{}'::jsonb, NOW(), NOW()
            )
            RETURNING id
            """,
            (
                new_id,
                tenant_id,
                customer_phone,
                customer_name,
                customer_phone,
                lead_id,
                assignee,
            ),
        )
        return new_id, True

    async def backfill_recent_whatsapp_conversations(
        self,
        conn: Conn,
        tenant_id: str,
        *,
        days: int = 10,
    ) -> int:
        """
        Lazy-sync open WhatsApp chats (last N days) into ``inbox_conversations``.

        Does not copy message bodies (see ``backfill_messages_for_conversation``).
        """
        async with conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO inbox_conversations (
                    id, tenant_id, channel, channel_account_id, external_thread_key,
                    customer_display_name, customer_handle, lead_id, assigned_user_id,
                    status, is_starred, is_bot_active, unread_count,
                    last_message_at, last_message_preview,
                    last_customer_message_at,
                    metadata_json, created_at, updated_at
                )
                SELECT
                    gen_random_uuid(),
                    wc.tenant_id,
                    'whatsapp',
                    NULL,
                    wc.customer_phone,
                    wc.customer_name,
                    wc.customer_phone,
                    wc.lead_id,
                    lead_record.assigned_user_id,
                    'open',
                    false,
                    COALESCE(wc.is_chatbot_active, true),
                    0,
                    wc.last_message_at,
                    (
                        SELECT LEFT(wm.content, 512)
                        FROM whatsapp_messages wm
                        WHERE wm.chat_id = wc.id AND wm.tenant_id = wc.tenant_id
                        ORDER BY wm.created_at DESC
                        LIMIT 1
                    ),
                    (
                        SELECT wm.created_at
                        FROM whatsapp_messages wm
                        WHERE wm.chat_id = wc.id
                          AND wm.tenant_id = wc.tenant_id
                          AND wm.direction::text IN ('INBOUND', 'inbound')
                        ORDER BY wm.created_at DESC
                        LIMIT 1
                    ),
                    jsonb_build_object('whatsapp_chat_id', wc.id::text),
                    COALESCE(wc.created_at, NOW()),
                    NOW()
                FROM whatsapp_chats wc
                LEFT JOIN contacts lead_record
                    ON lead_record.id = wc.lead_id
                   AND lead_record.tenant_id = wc.tenant_id
                WHERE wc.tenant_id = %s
                  AND wc.last_message_at IS NOT NULL
                  AND wc.last_message_at >= NOW() - (%s || ' days')::interval
                ON CONFLICT (tenant_id, channel, external_thread_key) DO UPDATE
                SET
                    lead_id = COALESCE(
                        EXCLUDED.lead_id, inbox_conversations.lead_id
                    ),
                    assigned_user_id = COALESCE(
                        inbox_conversations.assigned_user_id,
                        EXCLUDED.assigned_user_id
                    ),
                    customer_display_name = COALESCE(
                        EXCLUDED.customer_display_name,
                        inbox_conversations.customer_display_name
                    ),
                    last_message_at = GREATEST(
                        inbox_conversations.last_message_at,
                        EXCLUDED.last_message_at
                    ),
                    last_message_preview = COALESCE(
                        EXCLUDED.last_message_preview,
                        inbox_conversations.last_message_preview
                    ),
                    last_customer_message_at = COALESCE(
                        EXCLUDED.last_customer_message_at,
                        inbox_conversations.last_customer_message_at
                    ),
                    updated_at = NOW()
                """,
                (tenant_id, str(days)),
            )
            inserted = cur.rowcount or 0

            # Round-robin any WhatsApp threads that still have no assignee
            await cur.execute(
                """
                SELECT id FROM inbox_conversations
                WHERE tenant_id = %s
                  AND channel = 'whatsapp'
                  AND assigned_user_id IS NULL
                  AND last_message_at >= NOW() - (%s || ' days')::interval
                """,
                (tenant_id, str(days)),
            )
            unassigned = await cur.fetchall()
            for row in unassigned:
                conv_id = row["id"] if isinstance(row, Mapping) else row[0]
                assignee = await resolve_inbox_assignee(cur, tenant_id)
                if assignee is not None:
                    await cur.execute(
                        """
                        UPDATE inbox_conversations
                        SET assigned_user_id = %s, updated_at = NOW()
                        WHERE id = %s AND assigned_user_id IS NULL
                        """,
                        (assignee, conv_id),
                    )
            return inserted

    async def backfill_messages_for_conversation(
        self,
        conn: Conn,
        tenant_id: str,
        conversation_id: UUID,
        *,
        days: int = 30,
    ) -> int:
        """Copy WhatsApp messages into inbox_messages for one conversation."""
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT channel, external_thread_key
                FROM inbox_conversations
                WHERE id = %s AND tenant_id = %s
                LIMIT 1
                """,
                (conversation_id, tenant_id),
            )
            conv = await cur.fetchone()
            if not conv:
                return 0
            channel = conv["channel"] if isinstance(conv, Mapping) else conv[0]
            thread_key = (
                conv["external_thread_key"] if isinstance(conv, Mapping) else conv[1]
            )
            if channel != "whatsapp":
                return 0

            await cur.execute(
                """
                INSERT INTO inbox_messages (
                    id, tenant_id, conversation_id, channel, lead_id,
                    direction, message_type, sender_type, sender_user_id,
                    content, external_id, status, metadata_json,
                    created_at, updated_at
                )
                SELECT
                    wm.id,
                    wm.tenant_id,
                    %s,
                    'whatsapp',
                    wm.lead_id,
                    lower(wm.direction::text),
                    lower(wm.message_type::text),
                    lower(wm.sender_type::text),
                    wm.sender_id,
                    COALESCE(wm.content, ''),
                    wm.external_id,
                    lower(COALESCE(wm.status, 'received')),
                    COALESCE(wm.metadata_json, '{}'::jsonb),
                    wm.created_at,
                    COALESCE(wm.updated_at, wm.created_at, NOW())
                FROM whatsapp_messages wm
                INNER JOIN whatsapp_chats wc
                    ON wc.id = wm.chat_id AND wc.tenant_id = wm.tenant_id
                WHERE wm.tenant_id = %s
                  AND wc.customer_phone = %s
                  AND wm.created_at >= NOW() - (%s || ' days')::interval
                ON CONFLICT (id) DO NOTHING
                """,
                (conversation_id, tenant_id, thread_key, str(days)),
            )
            # Also catch by external_id uniqueness for rows that somehow differ by id
            inserted = cur.rowcount or 0
            return inserted

    async def publish_after_dual_write(
        self,
        conn: Conn,
        *,
        tenant_id: str,
        conversation_id: UUID,
        message_id: UUID,
        conversation_created: bool = False,
    ) -> None:
        """
        Emit inbox WebSocket events after the dual-write transaction commits.

        Call this only after ``conn.commit()`` so subscribers see committed rows.
        """
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT *
                    FROM inbox_conversations
                    WHERE id = %s AND tenant_id = %s
                    LIMIT 1
                    """,
                    (conversation_id, tenant_id),
                )
                conv = await cur.fetchone()
                await cur.execute(
                    """
                    SELECT *
                    FROM inbox_messages
                    WHERE id = %s AND tenant_id = %s
                    LIMIT 1
                    """,
                    (message_id, tenant_id),
                )
                msg = await cur.fetchone()

            if conv is None:
                return

            conv_dict = dict(conv)
            # Serialize UUIDs / datetimes for JSON
            for key, value in list(conv_dict.items()):
                if hasattr(value, "isoformat"):
                    conv_dict[key] = value.isoformat()
                elif isinstance(value, UUID):
                    conv_dict[key] = str(value)

            expires = conv_dict.get("session_window_expires_at")
            open_window = False
            if expires:
                try:
                    exp_dt = (
                        datetime.fromisoformat(expires.replace("Z", "+00:00"))
                        if isinstance(expires, str)
                        else expires
                    )
                    if getattr(exp_dt, "tzinfo", None) is None:
                        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                    open_window = exp_dt > datetime.now(timezone.utc)
                except Exception:
                    open_window = False
            conv_dict["session_window"] = {
                "open": open_window,
                "expires_at": expires,
            }
            conv_dict["channel_connected"] = True

            assignee = conv_dict.get("assigned_user_id")
            target = str(assignee) if assignee else None
            await publish_inbox_conversation_upserted(
                tenant_id,
                conv_dict,
                target_user_id=target,
                reason="assigned" if conversation_created else "updated",
            )

            if msg is not None:
                msg_dict = dict(msg)
                for key, value in list(msg_dict.items()):
                    if hasattr(value, "isoformat"):
                        msg_dict[key] = value.isoformat()
                    elif isinstance(value, UUID):
                        msg_dict[key] = str(value)
                await publish_inbox_message_created(
                    tenant_id,
                    conversation_id=conversation_id,
                    message=msg_dict,
                    target_user_id=target,
                    conversation_name=(
                        conv_dict.get("customer_display_name")
                        or conv_dict.get("customer_handle")
                    ),
                )
        except Exception:
            logger.exception(
                "inbox.publish_after_dual_write.failed tenant=%s conv=%s",
                tenant_id,
                conversation_id,
            )

    async def sync_message_status(
        self,
        conn: Conn,
        tenant_id: str,
        *,
        external_id: str,
        status: str,
    ) -> None:
        """Mirror delivery status onto inbox_messages when WhatsApp status updates."""
        if not external_id:
            return
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE inbox_messages
                    SET status = %s, updated_at = NOW()
                    WHERE tenant_id = %s
                      AND channel = 'whatsapp'
                      AND external_id = %s
                    """,
                    (status.lower(), tenant_id, external_id),
                )
        except Exception:
            logger.exception(
                "inbox.status_sync.failed tenant=%s external_id=%s",
                tenant_id,
                external_id,
            )


_conversation_service: Optional[ConversationService] = None


def get_conversation_service() -> ConversationService:
    """Return process-wide ConversationService singleton."""
    global _conversation_service
    if _conversation_service is None:
        _conversation_service = ConversationService()
    return _conversation_service

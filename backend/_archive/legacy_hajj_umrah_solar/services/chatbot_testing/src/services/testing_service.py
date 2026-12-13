"""Run a dashboard test message through the chatbot engine."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional
from uuid import UUID, uuid4

import httpx

from backend.libs.auth.service_auth import create_service_token
from backend.libs.common.exceptions import ErrorCode
from backend.libs.common.logging import get_logger
from backend.libs.common.phone_formatter import format_phone_number
from backend.libs.db.connection import get_db_connection
from backend.services.chatbot_testing.src.base.exceptions import (
    ChatIdentityConflict,
    ChatbotTestingError,
)

logger = get_logger(__name__)

_CHANNEL = "whatsapp"
_TURN_TIMEOUT_SECONDS = 120.0

TurnPoster = Callable[[dict[str, Any]], Awaitable[tuple[int, Any]]]


@dataclass(frozen=True)
class ResolvedChat:
    """Existing WhatsApp chat the test turn will use."""

    chat_id: UUID
    phone_number: str


@dataclass(frozen=True)
class TestingTurnResult:
    """Reply returned by one chatbot turn."""

    tenant_id: str
    whatsapp_chat_id: UUID
    conversation_id: UUID
    reply: str
    status: str


@dataclass(frozen=True)
class ScenarioReset:
    """Counts after a test scenario is cleared. The WhatsApp chat row stays."""

    tenant_id: str
    whatsapp_chat_id: UUID
    phone_number: str
    messages_deleted: int
    engine_conversation_deleted: bool


def phone_digits(value: str) -> str:
    """Digits WhatsApp stores for a customer phone. ``+9230…`` and ``9230…`` match."""
    formatted = format_phone_number(value)
    if formatted:
        return formatted
    return re.sub(r"\D", "", value or "")


def same_whatsapp_phone(left: str, right: str) -> bool:
    """True when both values are the same WhatsApp customer number."""
    left_digits = phone_digits(left)
    right_digits = phone_digits(right)
    return bool(left_digits) and left_digits == right_digits


def build_turn_body(
    *,
    tenant_id: str,
    phone_number: str,
    whatsapp_chat_id: UUID,
    message: str,
    conversation_id: Optional[UUID] = None,
) -> dict[str, Any]:
    """Body for ``POST /api/v1/chatbot/turns``. Tenant is supplied by the caller."""
    body: dict[str, Any] = {
        "tenant_id": tenant_id,
        "channel": _CHANNEL,
        "phone_number": phone_number,
        "whatsapp_chat_id": str(whatsapp_chat_id),
        "message": message,
    }
    if conversation_id is not None:
        body["conversation_id"] = str(conversation_id)
    return body


def parse_turn_payload(status_code: int, payload: Any) -> tuple[UUID, str, str]:
    """Read conversation id, reply, and status. Raise when the engine rejects the turn."""
    if status_code != 200 or not isinstance(payload, dict):
        raise ChatbotTestingError(
            _upstream_message(status_code, payload),
            status_code=_client_status(status_code),
            details={"upstream_status": status_code},
        )
    reply = str(payload.get("reply") or "").strip()
    status = str(payload.get("status") or "").strip()
    raw_id = payload.get("conversation_id")
    if not reply or not status or not raw_id:
        raise ChatbotTestingError(
            "Chatbot returned an incomplete reply",
            status_code=502,
        )
    try:
        conversation_id = UUID(str(raw_id))
    except ValueError as exc:
        raise ChatbotTestingError(
            "Chatbot returned an invalid conversation id",
            status_code=502,
        ) from exc
    return conversation_id, reply, status


def _client_status(status_code: int) -> int:
    if 400 <= status_code < 500:
        return status_code
    return 502


def _upstream_message(status_code: int, payload: Any) -> str:
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, str) and error.strip():
            return error.strip()
        detail = payload.get("detail")
        if isinstance(detail, str) and detail.strip():
            return detail.strip()
        if isinstance(detail, dict):
            nested = detail.get("error") or detail.get("message")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
    return f"Chatbot returned status {status_code}"


class ChatbotTestingService:
    """Store the test transcript, then call the chatbot turn route."""

    def __init__(
        self,
        base_url: str,
        *,
        poster: Optional[TurnPoster] = None,
        timeout_seconds: float = _TURN_TIMEOUT_SECONDS,
    ) -> None:
        self._base_url = (base_url or "").strip().rstrip("/")
        self._poster = poster
        self._timeout_seconds = timeout_seconds

    async def send_turn(
        self,
        *,
        tenant_id: str,
        phone_number: str,
        whatsapp_chat_id: UUID,
        message: str,
        conversation_id: Optional[UUID] = None,
    ) -> TestingTurnResult:
        """Use the existing WhatsApp chat, record the line, and return the engine reply."""
        chat = await self.resolve_chat(
            tenant_id=tenant_id,
            phone_number=phone_number,
            whatsapp_chat_id=whatsapp_chat_id,
        )
        await self.record_message(
            tenant_id=tenant_id,
            chat_id=chat.chat_id,
            direction="INBOUND",
            sender_type="CUSTOMER",
            content=message,
            status="received",
        )
        body = build_turn_body(
            tenant_id=tenant_id,
            phone_number=chat.phone_number,
            whatsapp_chat_id=chat.chat_id,
            message=message,
            conversation_id=conversation_id,
        )
        status_code, payload = await self._post_turn(body)
        resolved_id, reply, status = parse_turn_payload(status_code, payload)
        await self.record_message(
            tenant_id=tenant_id,
            chat_id=chat.chat_id,
            direction="OUTBOUND",
            sender_type="BOT",
            content=reply,
            status="sent",
        )
        return TestingTurnResult(
            tenant_id=tenant_id,
            whatsapp_chat_id=chat.chat_id,
            conversation_id=resolved_id,
            reply=reply,
            status=status,
        )

    async def resolve_chat(
        self,
        *,
        tenant_id: str,
        phone_number: str,
        whatsapp_chat_id: UUID,
    ) -> ResolvedChat:
        """Return the existing WhatsApp chat for this tenant.

        Phone values are compared the same way WhatsApp stores them, so
        ``+9230…`` matches ``9230…``. This does not create a chat.
        """
        mismatch: Optional[tuple[UUID, str]] = None
        by_phone: Optional[tuple[UUID, str]] = None
        async with get_db_connection(tenant_id) as conn:
            by_id = await self._chat_by_id(conn, tenant_id, whatsapp_chat_id)
            if by_id is not None:
                stored_id, stored_phone = by_id
                if same_whatsapp_phone(phone_number, stored_phone):
                    return ResolvedChat(chat_id=stored_id, phone_number=stored_phone)
                mismatch = (stored_id, stored_phone)
            else:
                by_phone = await self._chat_by_phone(conn, tenant_id, phone_number)
        if mismatch is not None:
            stored_id, stored_phone = mismatch
            raise ChatIdentityConflict(
                f"This WhatsApp chat belongs to {stored_phone}. Enter that number.",
                whatsapp_chat_id=stored_id,
            )
        if by_phone is not None:
            stored_id, _stored_phone = by_phone
            raise ChatIdentityConflict(
                (
                    f"This phone already has WhatsApp chat {stored_id}. "
                    "Use that chat id."
                ),
                whatsapp_chat_id=stored_id,
            )
        raise ChatbotTestingError(
            (
                "No WhatsApp chat exists for this number and chat id. "
                "Use a phone and chat id from an existing WhatsApp conversation."
            ),
            status_code=404,
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
        )

    async def reset_scenario(
        self,
        *,
        tenant_id: str,
        phone_number: str,
        whatsapp_chat_id: UUID,
    ) -> ScenarioReset:
        """Drop the engine conversation and message history for one existing chat.

        ``whatsapp_chats`` is kept, so the same phone and chat id can start again.
        """
        chat = await self.resolve_chat(
            tenant_id=tenant_id,
            phone_number=phone_number,
            whatsapp_chat_id=whatsapp_chat_id,
        )
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    DELETE FROM inbox_messages AS message
                    USING inbox_conversations AS conversation
                    WHERE message.conversation_id = conversation.id
                      AND message.tenant_id = %s
                      AND conversation.tenant_id = %s
                      AND conversation.channel = 'whatsapp'
                      AND conversation.external_thread_key = %s
                    """,
                    (tenant_id, tenant_id, chat.phone_number),
                )
                await cur.execute(
                    """
                    UPDATE inbox_conversations
                    SET last_message_at = NULL,
                        last_message_preview = NULL,
                        last_customer_message_at = NULL,
                        unread_count = 0,
                        updated_at = NOW()
                    WHERE tenant_id = %s
                      AND channel = 'whatsapp'
                      AND external_thread_key = %s
                    """,
                    (tenant_id, chat.phone_number),
                )
                await cur.execute(
                    """
                    DELETE FROM chatbot_conversations
                    WHERE tenant_id = %s AND whatsapp_chat_id = %s
                    """,
                    (tenant_id, chat.chat_id),
                )
                engine_deleted = cur.rowcount > 0
                await cur.execute(
                    """
                    DELETE FROM whatsapp_messages
                    WHERE tenant_id = %s AND chat_id = %s
                    """,
                    (tenant_id, chat.chat_id),
                )
                messages_deleted = cur.rowcount
                await cur.execute(
                    """
                    UPDATE whatsapp_chats
                    SET last_message_at = NULL, updated_at = NOW()
                    WHERE tenant_id = %s AND id = %s
                    """,
                    (tenant_id, chat.chat_id),
                )
            await conn.commit()
        logger.info(
            "chatbot_testing.scenario_reset tenant_id=%s chat_id=%s "
            "messages_deleted=%s engine_deleted=%s",
            tenant_id,
            chat.chat_id,
            messages_deleted,
            engine_deleted,
        )
        return ScenarioReset(
            tenant_id=tenant_id,
            whatsapp_chat_id=chat.chat_id,
            phone_number=chat.phone_number,
            messages_deleted=messages_deleted,
            engine_conversation_deleted=engine_deleted,
        )

    async def record_message(
        self,
        *,
        tenant_id: str,
        chat_id: UUID,
        direction: str,
        sender_type: str,
        content: str,
        status: str,
    ) -> None:
        """Append one transcript row the engine reads on the next turn."""
        message_id = uuid4()
        metadata = json.dumps({"source": "chatbot_testing"})
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO whatsapp_messages (
                        id, tenant_id, chat_id, lead_id, direction, message_type,
                        sender_type, content, external_id, status, metadata_json,
                        created_at
                    ) VALUES (
                        %s, %s, %s, NULL, %s, 'TEXT',
                        %s, %s, %s, %s, %s,
                        NOW()
                    )
                    """,
                    (
                        message_id,
                        tenant_id,
                        chat_id,
                        direction,
                        sender_type,
                        content,
                        str(message_id),
                        status,
                        metadata,
                    ),
                )
                await cur.execute(
                    """
                    UPDATE whatsapp_chats
                    SET last_message_at = NOW(), updated_at = NOW()
                    WHERE id = %s AND tenant_id = %s
                    """,
                    (chat_id, tenant_id),
                )
            await conn.commit()

    async def _post_turn(self, body: dict[str, Any]) -> tuple[int, Any]:
        if self._poster is not None:
            return await self._poster(body)
        if not self._base_url:
            raise ChatbotTestingError(
                "Chatbot service URL is not configured",
                status_code=503,
                error_code=ErrorCode.CONFIGURATION_ERROR,
            )
        try:
            token = create_service_token(
                caller="chatbot_testing",
                target="chatbot",
                scopes=["chatbot:invoke"],
            )
        except RuntimeError as exc:
            raise ChatbotTestingError(
                "Internal service authentication is not configured",
                status_code=503,
                error_code=ErrorCode.CONFIGURATION_ERROR,
            ) from exc
        url = f"{self._base_url}/api/v1/chatbot/turns"
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            logger.error(
                "chatbot_testing.upstream_error tenant_id=%s err=%s",
                body.get("tenant_id"),
                type(exc).__name__,
            )
            raise ChatbotTestingError(
                "Chatbot service is unavailable",
                status_code=502,
            ) from exc
        try:
            payload: Any = response.json()
        except ValueError:
            payload = None
        if response.status_code != 200:
            logger.error(
                "chatbot_testing.upstream_status status=%s tenant_id=%s",
                response.status_code,
                body.get("tenant_id"),
            )
        return response.status_code, payload

    @staticmethod
    async def _chat_by_id(
        conn: Any, tenant_id: str, chat_id: UUID
    ) -> Optional[tuple[UUID, str]]:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT id, customer_phone
                FROM whatsapp_chats
                WHERE tenant_id = %s AND id = %s
                LIMIT 1
                """,
                (tenant_id, chat_id),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return UUID(str(row["id"])), str(row["customer_phone"])

    @staticmethod
    async def _chat_by_phone(
        conn: Any, tenant_id: str, phone_number: str
    ) -> Optional[tuple[UUID, str]]:
        digits = phone_digits(phone_number)
        if not digits:
            return None
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT id, customer_phone
                FROM whatsapp_chats
                WHERE tenant_id = %s
                  AND regexp_replace(customer_phone, '[^0-9]', '', 'g') = %s
                LIMIT 1
                """,
                (tenant_id, digits),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return UUID(str(row["id"])), str(row["customer_phone"])

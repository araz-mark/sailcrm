import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import httpx
from fastapi import BackgroundTasks
from typing import List, Optional, Dict, Any, Tuple
from uuid import UUID, uuid4
from urllib.parse import quote, unquote, urlparse

from backend.libs.cache.lead_cache import get_lead_cache
from backend.libs.cache.lead_cache_keys import LeadCacheSection
from backend.libs.db.connection import get_db_connection
from backend.libs.contracts.models.whatsAppChat import WhatsAppConfig, WhatsAppChat
from backend.libs.contracts.models.whatsAppMessage import WhatsAppMessage, MessageDirection, MessageType, SenderType
from backend.services.whatsapp.src.adapters.gupshup_adapter import GupshupAdapter
from backend.services.whatsapp.src.services.whatsapp_config_service import get_whatsapp_config_service
from backend.services.whatsapp.src.events.whatsapp_events import (
    publish_whatsapp_message_created,
    serialize_whatsapp_message,
)
from backend.libs.common.logging import get_logger
from backend.libs.common.media_handler import get_media_handler
from backend.libs.common.phone_formatter import format_phone_number
from backend.libs.events.producer import publish_event
from backend.services.whatsapp.src.utils.chat_media import (
    attachment_message_type,
    extension_for_content_type,
    extension_of,
    gupshup_media_type,
    normalize_content_type,
    require_supported_attachment,
    sanitize_filename,
)
from backend.libs.common.config import get_config
from backend.services.inbox.src.services.conversation_service import (
    get_conversation_service,
)
from backend.services.whatsapp.src.integrations.chat_toggle import (
    LOOKUP_CONVERSATION,
    STATUS_UPDATE,
    WORKFLOW_RESUME,
    conversation_status_after_toggle,
)
from backend.services.whatsapp.src.integrations.dispatcher import (
    ChatbotTurnDispatcher,
    HttpChatbotTransport,
    InboundTurn,
    schedule_chatbot_turn,
    should_invoke_chatbot,
)
from backend.services.whatsapp.src.integrations.lead_link import (
    ensure_lead_for_whatsapp_customer,
)

logger = get_logger(__name__)


def _metadata_json_as_dict(value: Any) -> Dict[str, Any]:
    """Normalize ``metadata_json`` from DB (JSONB dict) or legacy JSON text."""
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        if not value.strip():
            return {}
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _is_loopback_base(base: str) -> bool:
    normalized = (base or "").strip().lower()
    return (
        normalized.startswith("http://127.0.0.1")
        or normalized.startswith("http://localhost")
        or normalized.startswith("https://127.0.0.1")
        or normalized.startswith("https://localhost")
    )


def _origin_from_url(raw: Optional[str]) -> Optional[str]:
    """Return scheme://host[:port] from a full URL or bare host."""
    value = (raw or "").strip()
    if not value:
        return None
    if "/api/v1/" in value:
        value = value.split("/api/v1/")[0]
    parsed = urlparse(value if "://" in value else f"https://{value}")
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def _media_storage_key_from_proxy(media_url: str) -> Optional[str]:
    """Extract storage key from `/api/v1/whatsapp/media/<key>` proxy URLs."""
    marker = "/api/v1/whatsapp/media/"
    if marker in media_url:
        return unquote(media_url.split(marker, 1)[1]).lstrip("/")
    if media_url.startswith("uploads/"):
        return media_url
    return None


def _attachment_display_name(media_url: str, filename: Optional[str]) -> str:
    """Readable attachment name, falling back to the media URL basename."""
    candidate = (filename or "").strip()
    if not candidate and media_url:
        candidate = unquote(urlparse(media_url).path.rsplit("/", 1)[-1])
    return sanitize_filename(candidate, fallback="attachment")


def _media_placeholder(message_type: str, filename: Optional[str]) -> str:
    """Thread preview text for a media message sent without a caption."""
    normalized = (message_type or "").strip().lower()
    if normalized == MessageType.IMAGE.value:
        return "[Photo]"
    if normalized == MessageType.DOCUMENT.value:
        return f"[Document: {filename}]" if filename else "[Document]"
    if normalized == MessageType.AUDIO.value:
        return "[Voice note]"
    return "[Media]"


class _BotReplySender:
    """One ``send_message`` call, which inserts one outbound ``whatsapp_messages`` row."""

    def __init__(self, service: "WhatsAppService") -> None:
        self._service = service

    async def send_reply(
        self,
        *,
        tenant_id: str,
        phone_number: str,
        reply: str,
    ) -> None:
        """Send the engine reply as the bot."""
        await self._service.send_message(
            tenant_id=tenant_id,
            customer_phone=phone_number,
            content=reply,
            message_type=MessageType.TEXT,
            sender_type=SenderType.BOT,
            sender_id=None,
            metadata={"source": "chatbot_engine"},
        )


class WhatsAppService:
    """Business logic for WhatsApp messaging using Raw SQL for AsyncPG."""

    def __init__(self):
        self.config_service = get_whatsapp_config_service()
        self.media_handler = get_media_handler()

    async def get_or_create_chat(
        self,
        conn: Any,
        tenant_id: str,
        customer_phone: str,
        lead_id: Optional[UUID] = None,
        customer_name: Optional[str] = None,
    ) -> WhatsAppChat:
        """Get existing chat or create a new session; backfill ``lead_id`` when missing."""
        session_id = f"wa:{customer_phone}"
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT id, tenant_id, lead_id, session_id, conversation_id,
                       customer_phone, customer_name, is_chatbot_active,
                       last_message_at, created_at, updated_at
                FROM whatsapp_chats
                WHERE tenant_id = %s AND customer_phone = %s
                LIMIT 1
                """,
                (tenant_id, customer_phone),
            )
            row = await cur.fetchone()

            if row:
                chat = WhatsAppChat(**dict(row))
                if lead_id and chat.lead_id is None:
                    await cur.execute(
                        """
                        UPDATE whatsapp_chats
                        SET lead_id = %s, updated_at = NOW()
                        WHERE id = %s AND lead_id IS NULL
                        """,
                        (lead_id, chat.id),
                    )
                    chat.lead_id = lead_id
                if customer_name and customer_name not in {"", "Unknown"}:
                    await cur.execute(
                        """
                        UPDATE whatsapp_chats
                        SET customer_name = COALESCE(NULLIF(%s, ''), customer_name),
                            updated_at = NOW()
                        WHERE id = %s
                          AND (customer_name IS NULL OR customer_name = 'Unknown')
                        """,
                        (customer_name, chat.id),
                    )
                return chat

            new_id = uuid4()
            await cur.execute(
                """
                INSERT INTO whatsapp_chats (
                    id, tenant_id, customer_phone, session_id, lead_id,
                    customer_name, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW())
                RETURNING id, tenant_id, lead_id, session_id, conversation_id,
                          customer_phone, customer_name, is_chatbot_active,
                          last_message_at, created_at, updated_at
                """,
                (new_id, tenant_id, customer_phone, session_id, lead_id, customer_name),
            )
            new_row = await cur.fetchone()
            return WhatsAppChat(**dict(new_row))

    async def _download_media(self, url: str) -> Tuple[Optional[bytes], Optional[str]]:
        """Download media from external URL."""
        if not url:
            return None, None
            
        async with httpx.AsyncClient() as client:
            try:
                resp = await client.get(url, timeout=30.0)
                resp.raise_for_status()
                content_type = resp.headers.get("Content-Type", "application/octet-stream")
                return resp.content, content_type
            except Exception as e:
                logger.error(f"Failed to download media from {url}: {e}")
                return None, None
    
    async def send_interactive_list_message(
        self,
        tenant_id: str,
        customer_phone: str,
        content: str,
        metadata: Dict[str, Any]
    ) -> WhatsAppMessage:
        """Send formatted list message via Gupshup."""
        config = await self.config_service.get_config(tenant_id)
        if not config:
            raise ValueError(f"WhatsApp not configured for tenant {tenant_id}")

        adapter = GupshupAdapter(config.api_key, config.app_id or "")
        
        # Construct Sections
        sections = []
        
        # 1. Computed Packages
        custom_pkgs = metadata.get("packages", {}).get("packages", [])
        if custom_pkgs:
            rows = []
            for p in custom_pkgs:
                # ID: We need a way to reference this. Using Name or ID?
                # If we use ID, the user click sends back the ID. The chatbot must handle it.
                # Currently Chatbot expects text queries.
                # Strategy: Send back "View Pkg <Name>" or similar?
                # Ideally, we send the Package Name as the ID so the bot sees "Makkah Hotel..."?
                # Or we send a special prefix.
                # Let's use the Package Name as the ID for now, as that's most human readable if it falls back to text.
                # Better: Use the ID, but ensure we handle the selection webhook to forward "Show me package <ID>" to bot?
                # For now, let's use the Package Name as the Postback ID.
                rows.append({
                    "id": f"PKG_SELECT:{p.get('package_id', '')}",
                    "title": p.get("makkah_hotel", {}).get("name", "Package")[:24],
                    "description": f"{p.get('pricing', {}).get('currency', 'PKR')} {p.get('pricing', {}).get('per_person_adult', 0)}"
                })
            sections.append({"title": "Custom Packages", "rows": rows})

        # 2. Group Packages
        group_pkgs = metadata.get("umrah_packages", {}).get("items", [])
        if group_pkgs:
            rows = []
            for p in group_pkgs:
                rows.append({
                    "id": f"PKG_SELECT:{p.get('package_id', '')}",
                    "title": p.get("package_name", "Package")[:24],
                    "description": f"{p.get('currency', 'PKR')} {p.get('price_double', 0)}"
                })
            sections.append({"title": "Group Packages", "rows": rows})

        external_id = None
        
        try:
            # Send List
            response = await adapter.send_interactive_list(
                to=customer_phone,
                source=config.phone_number,
                body_text=content[:1000], # Limit body length
                button_text="View Packages",
                list_title="Available Packages",
                sections=sections
            )
            external_id = response.get("messageId")
            
        except Exception as e:
            logger.error(f"Failed to send list message, falling back to text: {e}")
            # Fallback
            return await self.send_message(
                tenant_id=tenant_id,
                customer_phone=customer_phone,
                content=content,
                sender_type=SenderType.BOT,
                metadata=metadata
            )

        # Record in DB
        async with get_db_connection(tenant_id) as conn:
            chat = await self.get_or_create_chat(conn, tenant_id, customer_phone)
            new_id = uuid4()
            metadata_json = json.dumps(metadata)
            
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO whatsapp_messages (
                        id, tenant_id, chat_id, lead_id, direction, message_type,
                        sender_type, content, external_id, sender_id,
                        status, metadata_json, created_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, NOW()
                    )
                    RETURNING *
                    """,
                    (
                        new_id, tenant_id, chat.id, chat.lead_id,
                        MessageDirection.OUTBOUND.name, "INTERACTIVE",
                        SenderType.BOT.name, content, external_id, None,
                        "sent", metadata_json
                    )
                )
                new_row = await cur.fetchone()
                
                # Update Chat Time
                await cur.execute("UPDATE whatsapp_chats SET last_message_at = NOW() WHERE id = %s", (chat.id,))
                await conn.commit()

                try:
                    inbox_result = await get_conversation_service().dual_write_whatsapp_message(
                        conn,
                        tenant_id=tenant_id,
                        customer_phone=customer_phone,
                        customer_name=chat.customer_name,
                        lead_id=chat.lead_id,
                        assigned_user_id=None,
                        message_id=new_id,
                        direction=MessageDirection.OUTBOUND,
                        message_type=MessageType.INTERACTIVE,
                        sender_type=SenderType.BOT,
                        content=content,
                        external_id=external_id,
                        status="sent",
                        metadata_json=metadata,
                        sender_user_id=None,
                        created_at=new_row.get("created_at"),
                    )
                    await conn.commit()
                    if inbox_result is not None:
                        await get_conversation_service().publish_after_dual_write(
                            conn,
                            tenant_id=tenant_id,
                            conversation_id=inbox_result.conversation_id,
                            message_id=new_id,
                            conversation_created=inbox_result.created_new,
                        )
                except Exception as e:
                    logger.error("Failed to dual-write interactive WhatsApp to inbox: %s", e)
                
                # Publish Event
                try:
                    event_payload = {
                        "target_user_id": str(tenant_id),
                        "message": {
                            "type": "chat_message",
                            "lead_id": str(chat.lead_id) if chat.lead_id else None,
                            "data": _metadata_json_as_dict(new_row.get("metadata_json")),
                            "id": str(new_row['id']),
                            "content": content,
                            "direction": "outbound",
                            "message_type": "interactive",
                            "status": "sent",
                            "created_at": new_row['created_at'].isoformat()
                        }
                    }
                    await publish_event("notifications", event_payload)
                except Exception as e:
                    logger.error(f"Failed to publish output event: {e}")

                return WhatsAppMessage(**new_row)

    async def send_message(
        self, 
        tenant_id: str, 
        customer_phone: str, 
        content: str, 
        message_type: MessageType = MessageType.TEXT,
        sender_type: SenderType = SenderType.AGENT,
        sender_id: Optional[UUID] = None,
        template_id: Optional[str] = None,
        template_params: Optional[List[str]] = None,
        media_url: Optional[str] = None,
        caption: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        lead_id: Optional[UUID] = None,
        filename: Optional[str] = None,
    ) -> WhatsAppMessage:
        """Send message via Gupshup and record in DB."""
        config = await self.config_service.get_config(tenant_id)
        if not config:
            raise ValueError(f"WhatsApp not configured for tenant {tenant_id}")

        adapter = GupshupAdapter(config.api_key, config.app_id or "")
        external_id = None
        formatted_phone = format_phone_number(customer_phone) or customer_phone
        
        # Send via API
        if message_type.value == MessageType.TEMPLATE.value and template_id:
            response = await adapter.send_template_message(
                to=formatted_phone, source=config.phone_number,
                template_id=template_id, params=template_params or []
            )
        elif (
            message_type.value
            in [
                MessageType.IMAGE.value,
                MessageType.DOCUMENT.value,
                MessageType.AUDIO.value,
            ]
            and media_url
        ):
            # An image keeps the ``image`` payload only for JPEG/PNG; anything
            # else (gif, webp, pdf, office) is delivered as a document.
            file_type = gupshup_media_type(message_type.value, filename)
            document_name = _attachment_display_name(media_url, filename)
            final_media_url = await self._resolve_outbound_media_url(
                media_url=media_url,
                webhook_url=getattr(config, "webhook_url", None),
            )
            try:
                response = await adapter.send_media_message(
                    to=formatted_phone,
                    source=config.phone_number,
                    media_type=file_type,
                    media_url=final_media_url,
                    caption=caption,
                    filename=document_name if file_type == "file" else None,
                )
            except Exception as e:
                logger.error(
                    "Failed to send media message. Error: %s URL: %s",
                    e,
                    final_media_url,
                )
                raise ValueError(
                    f"Failed to send WhatsApp {file_type} to customer. "
                    "Confirm the media URL is publicly reachable (ngrok/public gateway "
                    "or Supabase signed URL) and try again."
                ) from e
        else:
            response = await adapter.send_text_message(
                to=formatted_phone, source=config.phone_number, message=content
            )

        external_id = response.get("messageId")
        
        async with get_db_connection(tenant_id) as conn:
            chat = await self.get_or_create_chat(
                conn, tenant_id, formatted_phone, lead_id=lead_id
            )
            resolved_lead_id = lead_id or chat.lead_id
            
            new_id = uuid4()
            
            # Prepare Metadata JSON (the thread reads media_url + filename)
            display_filename = (
                _attachment_display_name(media_url, filename)
                if media_url
                else (filename or "")
            )
            meta_dict: Dict[str, Any] = {}
            if media_url:
                meta_dict["media_url"] = media_url
            if display_filename:
                meta_dict["filename"] = display_filename
                if message_type.value in (
                    MessageType.IMAGE.value,
                    MessageType.DOCUMENT.value,
                ):
                    meta_dict["content_type"] = normalize_content_type(
                        None, display_filename
                    )
            if message_type.value == MessageType.AUDIO.value:
                meta_dict["is_voice_note"] = True
            if metadata:
                meta_dict.update(metadata)

            metadata_json = json.dumps(meta_dict)

            # Content for DB: the caption is what the bubble shows, and a bare
            # attachment still needs a readable placeholder for previews.
            if media_url:
                final_content = content or caption or _media_placeholder(
                    message_type.value, display_filename
                )
            else:
                final_content = content or caption or ""

            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO whatsapp_messages (
                        id, tenant_id, chat_id, lead_id, direction, message_type,
                        sender_type, content, external_id, sender_id,
                        status, metadata_json, created_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, NOW()
                    )
                    RETURNING *
                    """,
                    (
                        new_id, tenant_id, chat.id, resolved_lead_id,
                        MessageDirection.OUTBOUND.name, message_type.name,
                        sender_type.name, final_content, external_id, sender_id,
                        "sent", metadata_json
                    )
                )
                new_row = await cur.fetchone()
                
                # Update Chat Time
                await cur.execute(
                    "UPDATE whatsapp_chats SET last_message_at = NOW() WHERE id = %s",
                    (chat.id,)
                )
                await conn.commit()

                # Team Inbox dual-write (whatsapp_* remains source of truth)
                try:
                    inbox_result = await get_conversation_service().dual_write_whatsapp_message(
                        conn,
                        tenant_id=tenant_id,
                        customer_phone=formatted_phone,
                        customer_name=chat.customer_name,
                        lead_id=resolved_lead_id,
                        assigned_user_id=None,
                        message_id=new_id,
                        direction=MessageDirection.OUTBOUND,
                        message_type=message_type,
                        sender_type=sender_type,
                        content=final_content,
                        external_id=external_id,
                        status="sent",
                        metadata_json=meta_dict,
                        sender_user_id=sender_id,
                        created_at=new_row.get("created_at"),
                    )
                    await conn.commit()
                    if inbox_result is not None:
                        await get_conversation_service().publish_after_dual_write(
                            conn,
                            tenant_id=tenant_id,
                            conversation_id=inbox_result.conversation_id,
                            message_id=new_id,
                            conversation_created=inbox_result.created_new,
                        )
                except Exception as e:
                    logger.error("Failed to dual-write outbound WhatsApp to inbox: %s", e)

                try:
                    payload = serialize_whatsapp_message(
                        message_id=new_row["id"],
                        chat_id=new_row["chat_id"],
                        lead_id=resolved_lead_id,
                        content=final_content,
                        message_type=message_type,
                        sender_type=sender_type,
                        direction=MessageDirection.OUTBOUND,
                        external_id=external_id,
                        status=str(new_row.get("status") or "sent"),
                        created_at=new_row.get("created_at"),
                        sender_id=sender_id,
                        metadata_json=meta_dict,
                    )
                    await publish_whatsapp_message_created(tenant_id, payload)
                except Exception as e:
                    logger.error("Failed to publish outbound WhatsApp tenant event: %s", e)

                return WhatsAppMessage(**new_row)

    async def _resolve_outbound_media_url(
        self,
        *,
        media_url: str,
        webhook_url: Optional[str] = None,
    ) -> str:
        """
        Build a publicly fetchable HTTPS URL for Gupshup.

        Prefer a storage signed URL (Supabase/GCP) so Gupshup does not need to
        reach the local API gateway. Fall back to the public ngrok/gateway origin.
        """
        if media_url.startswith("http://") or media_url.startswith("https://"):
            if _is_loopback_base(media_url):
                raise ValueError(
                    "Media URL is localhost and not reachable by WhatsApp/Gupshup. "
                    "Set WHATSAPP_WEBHOOK_URL to your public ngrok URL."
                )
            return media_url

        storage_key = _media_storage_key_from_proxy(media_url)
        if storage_key and self.media_handler.storage_backend in {"supabase", "gcp"}:
            try:
                # Signing hits the storage API; keep it off the event loop so
                # other sends are not serialized behind this round trip.
                signed = await asyncio.to_thread(
                    self.media_handler.get_download_url,
                    storage_key,
                    3600,
                )
                if isinstance(signed, str) and signed.startswith("http"):
                    return signed
            except Exception as exc:
                logger.warning(
                    "whatsapp.media.signed_url_failed key=%s err=%s", storage_key, exc
                )

        candidates = [
            (os.getenv("WHATSAPP_WEBHOOK_URL") or "").strip(),
            (webhook_url or "").strip(),
            (get_config().microservice.public_gateway_base_url or "").strip(),
            (os.getenv("SERVICE_PUBLIC_GATEWAY_BASE_URL") or "").strip(),
        ]
        for candidate in candidates:
            origin = _origin_from_url(candidate)
            if origin and not _is_loopback_base(origin):
                path = media_url if media_url.startswith("/") else f"/{media_url}"
                return f"{origin.rstrip('/')}{path}"

        raise ValueError(
            "Cannot send WhatsApp media: no public media base URL. "
            "Set WHATSAPP_WEBHOOK_URL (ngrok) or use MEDIA_STORAGE_BACKEND=supabase."
        )

    async def _mirror_inbound_media_to_lead_documents(
        self,
        *,
        tenant_id: str,
        lead_id: UUID,
        content: bytes,
        filename: str,
        content_type: Optional[str],
        msg_type: str,
        caption: Optional[str],
        whatsapp_message_id: UUID,
    ) -> Optional[UUID]:
        """
        Copy inbound WhatsApp image/PDF/document bytes into ``client_documents``
        so processing staff can open them from the lead Documents tab.
        """
        from backend.services.documents.src.api.schemas import ClientDocumentType
        from backend.services.documents.src.services.documents_service import (
            get_documents_service,
        )

        mime = (content_type or "").split(";")[0].strip().lower()
        lower_name = (filename or "").lower()
        is_image = mime.startswith("image/") or lower_name.endswith(
            (".jpg", ".jpeg", ".png", ".gif", ".webp")
        )
        is_document = mime in {
            "application/pdf",
            "application/msword",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        } or lower_name.endswith((".pdf", ".doc", ".docx"))

        # Skip audio/video/unsupported types — Documents tab only accepts images/PDFs/Office.
        if not (is_image or is_document or msg_type in {"image", "file", "document"}):
            return None
        if msg_type in {"audio", "video"}:
            return None

        document_type = ClientDocumentType.OTHER
        display = (caption or "").strip()
        if not display:
            display = Path(filename).stem.replace("_", " ").strip() or "WhatsApp attachment"
        title = f"WhatsApp — {display}"[:200]

        # Ensure a documents-compatible extension exists for validate_upload.
        safe_name = filename
        if not Path(safe_name).suffix:
            if is_image:
                safe_name = f"{safe_name}.jpg"
            elif mime == "application/pdf" or msg_type in {"file", "document"}:
                safe_name = f"{safe_name}.pdf"

        created = await get_documents_service().upload_document_bytes(
            tenant_id,
            lead_id=lead_id,
            content=content,
            filename=safe_name,
            content_type=content_type or ("image/jpeg" if is_image else "application/pdf"),
            document_type=document_type,
            title=title,
            uploaded_by=None,
        )
        logger.info(
            "whatsapp.inbound.mirrored_to_documents tenant=%s lead_id=%s doc_id=%s wa_msg=%s",
            tenant_id,
            lead_id,
            created.id,
            whatsapp_message_id,
        )
        return created.id

    async def upload_media(
        self,
        tenant_id: str,
        content: bytes,
        filename: str,
        content_type: str,
        lead_id: Optional[UUID] = None
    ) -> Tuple[str, str, str, str]:
        """Store a chat attachment.

        Returns ``(relative_path, url, content_type, display_filename)`` where
        the last item is the readable name kept in message metadata, so the
        thread can label a document instead of showing the storage key.
        """
        display_name = sanitize_filename(filename, fallback="attachment")
        normalized_type = require_supported_attachment(
            display_name, content_type, len(content)
        )

        normalized_content = content
        if attachment_message_type(display_name, normalized_type) == "audio":
            from backend.services.whatsapp.src.utils.audio_convert import (
                normalize_whatsapp_audio,
            )

            normalized_content, normalized_type, display_name = await normalize_whatsapp_audio(
                content, normalized_type, display_name
            )

        unique_name = self.media_handler.generate_unique_filename(display_name)
        relative_path, url = await self.media_handler.save_file_content(
            content=normalized_content,
            filename=unique_name,
            content_type=normalized_type,
            entity_type="whatsapp",
            tenant_id=tenant_id,
            entity_id=str(lead_id) if lead_id else "temp",
        )
        return relative_path, url, normalized_type, display_name

    async def link_session_to_conversation(
        self,
        tenant_id: str,
        session_id: str,
        conversation_id: UUID,
    ) -> None:
        """Set ``whatsapp_chats.conversation_id`` for a WA session."""
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE whatsapp_chats
                    SET conversation_id = %s, updated_at = NOW()
                    WHERE tenant_id = %s AND session_id = %s
                    """,
                    (conversation_id, tenant_id, session_id),
                )
            await conn.commit()

    async def _deliver_engine_reply(self, turn: InboundTurn) -> None:
        """Call ``POST /api/v1/chatbot/turns`` and send the reply once.

        Scheduled after the inbound row is committed so the webhook can ack
        before the model returns.
        """
        try:
            dispatcher = ChatbotTurnDispatcher(
                HttpChatbotTransport(),
                _BotReplySender(self),
            )
            await dispatcher.deliver(turn)
        except Exception:
            logger.exception(
                "whatsapp.chatbot.turn_failed tenant_id=%s",
                turn.tenant_id,
            )

    async def _process_inbound_message(
        self,
        dest: str,
        src: str,
        profile_name: str,
        text: str,
        msg_type: str,
        media_url: Optional[str],
        external_id: str,
        caption: Optional[str] = None,
        media_filename: Optional[str] = None,
        media_content_type: Optional[str] = None,
        is_voice_note: bool = False,
        provider_payload: Optional[Dict[str, Any]] = None,
        background_tasks: Optional[BackgroundTasks] = None,
    ) -> None:
        """Core logic to process an inbound message and save to DB."""
        normalized_type = (msg_type or "text").strip().lower()
        if normalized_type == "voice":
            normalized_type = "audio"
            is_voice_note = True
        msg_type = normalized_type
        # Tenant lookup via SECURITY DEFINER (no RLS tenant context yet).
        async with get_db_connection() as lookup_conn:
            async with lookup_conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT tenant_id, is_chatbot_enabled
                    FROM whatsapp_tenant_by_phone(%s)
                    """,
                    (dest,),
                )
                config_row = await cur.fetchone()

        if not config_row:
            logger.error("No tenant found for destination phone %s", dest)
            return

        tenant_id = config_row["tenant_id"]
        tenant_master_chatbot = config_row.get("is_chatbot_enabled")
        formatted_phone = format_phone_number(src) or src

        # Link the thread to a CRM lead before the chat row exists, so the
        # message, its media folder and the inbox conversation all carry it.
        # A first message from an unknown number creates the lead here.
        resolved_lead_id = await ensure_lead_for_whatsapp_customer(
            tenant_id=tenant_id,
            phone_number=formatted_phone,
            display_name=profile_name,
        )

        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                # 1. Chat session (unique per tenant + phone)
                chat = await self.get_or_create_chat(
                    conn,
                    tenant_id,
                    formatted_phone,
                    lead_id=resolved_lead_id,
                    customer_name=profile_name,
                )
                lead_id = chat.lead_id or resolved_lead_id
                assigned_user_id: Optional[UUID] = None

                # 3. Media Logic — download from Gupshup and persist to Supabase/local storage
                final_content = text or ""
                final_media_url = None
                inbound_filename: Optional[str] = None
                inbound_content_type: Optional[str] = None
                inbound_media_bytes: Optional[bytes] = None
                inbound_size_bytes: Optional[int] = None
                db_msg_type = MessageType.TEXT

                if msg_type in ["image", "file", "audio", "video", "document"]:
                    if media_url:
                        content_bytes, content_type = await self._download_media(media_url)
                        if content_bytes:
                            inbound_media_bytes = content_bytes
                            inbound_size_bytes = len(content_bytes)
                            inbound_content_type = normalize_content_type(
                                media_content_type or content_type,
                                media_filename,
                            )
                            extension = (
                                extension_of(media_filename)
                                or extension_for_content_type(inbound_content_type)
                            )
                            display_name = sanitize_filename(
                                media_filename,
                                fallback=f"whatsapp_{int(datetime.now().timestamp())}",
                            )
                            if extension and not extension_of(display_name):
                                display_name = f"{display_name}.{extension}"
                            inbound_filename = display_name

                            # Persist WhatsApp voice notes with an explicit codecs
                            # hint when Ogg so browsers pick the right decoder.
                            store_type = inbound_content_type
                            if (
                                msg_type == "audio"
                                and "ogg" in store_type
                                and "codecs" not in store_type
                            ):
                                store_type = "audio/ogg; codecs=opus"

                            storage_name = self.media_handler.generate_unique_filename(
                                display_name
                            )
                            try:
                                relative_path, _ = await self.media_handler.save_file_content(
                                    content=content_bytes,
                                    filename=storage_name,
                                    content_type=store_type,
                                    entity_type="whatsapp",
                                    tenant_id=tenant_id,
                                    entity_id=str(lead_id or chat.id),
                                )
                            except Exception:
                                # A storage rejection (bucket MIME whitelist, quota,
                                # network) must not drop the message itself: the
                                # agent still needs to see that something arrived.
                                logger.exception(
                                    "whatsapp.inbound.media_store_failed type=%s filename=%s",
                                    msg_type,
                                    display_name,
                                )
                                final_media_url = None
                            else:
                                safe_path = "/".join(
                                    quote(part) for part in relative_path.split("/")
                                )
                                final_media_url = f"/api/v1/whatsapp/media/{safe_path}"

                            if msg_type == "audio":
                                final_content = caption or (
                                    "[Voice note]" if is_voice_note else "[Audio]"
                                )
                            else:
                                final_content = caption or _media_placeholder(
                                    "image" if msg_type == "image" else "document",
                                    display_name,
                                )

                            if msg_type == "image":
                                db_msg_type = MessageType.IMAGE
                            elif msg_type in ["file", "document"]:
                                db_msg_type = MessageType.DOCUMENT
                            elif msg_type == "audio":
                                db_msg_type = MessageType.AUDIO
                            elif msg_type == "video":
                                db_msg_type = MessageType.VIDEO
                    else:
                        # Cloud API pass-through can deliver a media ``id`` with
                        # no ``link``; keep the readable name and flag the gap.
                        logger.warning(
                            "whatsapp.inbound.media_without_url type=%s filename=%s",
                            msg_type,
                            media_filename,
                        )
                        inbound_filename = sanitize_filename(
                            media_filename,
                            fallback=f"whatsapp_{int(datetime.now().timestamp())}",
                        )
                        if msg_type in {"file", "document"}:
                            final_content = caption or _media_placeholder(
                                "document", media_filename
                            )
                        elif msg_type == "image":
                            final_content = caption or _media_placeholder("image", None)

                # 4. Save message (dedupe by Gupshup/WhatsApp external id)
                new_id = uuid4()
                ext_id = external_id or str(new_id)
                meta_dict: Dict[str, Any] = {}
                if final_media_url:
                    meta_dict["media_url"] = final_media_url
                if inbound_filename:
                    meta_dict["filename"] = inbound_filename
                if inbound_content_type:
                    meta_dict["content_type"] = inbound_content_type
                if inbound_size_bytes:
                    meta_dict["size_bytes"] = inbound_size_bytes
                if msg_type == "audio":
                    meta_dict["is_voice_note"] = True
                meta_json = json.dumps(meta_dict)

                await cur.execute(
                    "SELECT id FROM whatsapp_messages WHERE external_id = %s",
                    (ext_id,),
                )
                if await cur.fetchone():
                    return

                await cur.execute(
                    """
                    INSERT INTO whatsapp_messages (
                        id, tenant_id, chat_id, lead_id, direction, sender_type,
                        message_type, content, external_id, status, metadata_json, created_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, NOW()
                    )
                    """,
                    (
                        new_id,
                        tenant_id,
                        chat.id,
                        lead_id,
                        MessageDirection.INBOUND.name,
                        SenderType.CUSTOMER.name,
                        db_msg_type.name,
                        final_content,
                        ext_id,
                        "received",
                        meta_json,
                    ),
                )

                await cur.execute(
                    "UPDATE whatsapp_chats SET last_message_at = NOW() WHERE id = %s",
                    (chat.id,),
                )
                await conn.commit()

                # Team Inbox dual-write
                try:
                    inbox_result = await get_conversation_service().dual_write_whatsapp_message(
                        conn,
                        tenant_id=tenant_id,
                        customer_phone=formatted_phone,
                        customer_name=profile_name or chat.customer_name,
                        lead_id=lead_id,
                        assigned_user_id=assigned_user_id,
                        message_id=new_id,
                        direction=MessageDirection.INBOUND,
                        message_type=db_msg_type,
                        sender_type=SenderType.CUSTOMER,
                        content=final_content,
                        external_id=ext_id,
                        status="received",
                        metadata_json=meta_dict,
                        sender_user_id=None,
                    )
                    await conn.commit()
                    if inbox_result is not None:
                        await get_conversation_service().publish_after_dual_write(
                            conn,
                            tenant_id=tenant_id,
                            conversation_id=inbox_result.conversation_id,
                            message_id=new_id,
                            conversation_created=inbox_result.created_new,
                        )
                except Exception as e:
                    logger.error("Failed to dual-write inbound WhatsApp to inbox: %s", e)

                # Mirror inbound images/PDFs into lead Documents tab (client_documents).
                if (
                    lead_id is not None
                    and inbound_media_bytes
                    and db_msg_type
                    in (MessageType.IMAGE, MessageType.DOCUMENT)
                ):
                    try:
                        doc_id = await self._mirror_inbound_media_to_lead_documents(
                            tenant_id=tenant_id,
                            lead_id=lead_id,
                            content=inbound_media_bytes,
                            filename=inbound_filename or "whatsapp_attachment",
                            content_type=inbound_content_type,
                            msg_type=msg_type,
                            caption=caption,
                            whatsapp_message_id=new_id,
                        )
                        if doc_id is not None:
                            meta_dict["client_document_id"] = str(doc_id)
                            await cur.execute(
                                """
                                UPDATE whatsapp_messages
                                SET metadata_json = %s
                                WHERE id = %s AND tenant_id = %s
                                """,
                                (json.dumps(meta_dict), new_id, tenant_id),
                            )
                            await conn.commit()
                    except Exception:
                        logger.exception(
                            "whatsapp.inbound.mirror_document_failed tenant=%s lead_id=%s",
                            tenant_id,
                            lead_id,
                        )

                # 5. Live CRM update
                try:
                    target_user_id = str(assigned_user_id) if assigned_user_id else None

                    payload = serialize_whatsapp_message(
                        message_id=new_id,
                        chat_id=chat.id,
                        lead_id=lead_id,
                        content=final_content,
                        message_type=db_msg_type,
                        sender_type=SenderType.CUSTOMER,
                        direction=MessageDirection.INBOUND,
                        external_id=ext_id,
                        status="received",
                        created_at=datetime.utcnow(),
                        metadata_json=meta_dict,
                    )
                    await publish_whatsapp_message_created(
                        tenant_id,
                        payload,
                        target_user_id=target_user_id,
                    )
                    if lead_id is not None:
                        await get_lead_cache().invalidate_sections(
                            tenant_id,
                            lead_id,
                            LeadCacheSection.WHATSAPP_RECENT,
                            LeadCacheSection.DOCUMENTS,
                        )
                except Exception as e:
                    logger.error("Failed to publish inbound WhatsApp tenant event: %s", e)

                if tenant_master_chatbot is True:
                    await cur.execute(
                        "SELECT is_chatbot_active FROM whatsapp_chats WHERE id = %s",
                        (chat.id,),
                    )
                    active_row = await cur.fetchone()
                    chat_active = bool(
                        active_row and active_row["is_chatbot_active"] is True
                    )
                    turn = InboundTurn(
                        tenant_id=tenant_id,
                        phone_number=formatted_phone,
                        whatsapp_chat_id=chat.id,
                        message=final_content or "",
                        master_enabled=True,
                        chat_active=chat_active,
                        message_type=db_msg_type.value,
                        provider_payload=provider_payload,
                    )
                    if should_invoke_chatbot(turn):
                        if background_tasks is not None:
                            background_tasks.add_task(self._deliver_engine_reply, turn)
                        else:
                            schedule_chatbot_turn(self._deliver_engine_reply(turn))

    async def _handle_cloud_api_webhook(
        self,
        payload: Dict[str, Any],
        background_tasks: Optional[BackgroundTasks] = None,
    ) -> None:
        """Parse Meta Cloud API format."""
        try:
            entry = payload.get("entry", [])
            for e in entry:
                changes = e.get("changes", [])
                for change in changes:
                    value = change.get("value", {})
                    # Ensure we have messages
                    if "messages" not in value:
                        continue
                        
                    metadata = value.get("metadata", {})
                    dest = metadata.get("display_phone_number") # This is the specific Business Phone
                    
                    contacts = {c["wa_id"]: c for c in value.get("contacts", [])}
                    
                    for msg in value.get("messages", []):
                        src = msg.get("from")
                        contact_info = contacts.get(src, {})
                        profile_name = contact_info.get("profile", {}).get("name") or "Unknown"
                        
                        msg_type = msg.get("type")
                        external_id = msg.get("id")
                        text = None
                        media_url = None
                        caption = None
                        media_filename = None
                        media_content_type = None
                        is_voice_note = False
                        
                        if msg_type == "text":
                            text = msg.get("text", {}).get("body")
                        elif msg_type in ["image", "document", "audio", "video", "sticker", "voice"]:
                            media_key = "audio" if msg_type == "voice" else msg_type
                            media_data = msg.get(media_key, {}) or msg.get(msg_type, {})
                            media_url = media_data.get("link") or media_data.get("url")
                            caption = media_data.get("caption")
                            media_filename = media_data.get("filename")
                            media_content_type = media_data.get("mime_type")
                            if msg_type == "document":
                                caption = caption or media_data.get("filename")
                            if msg_type in {"audio", "voice"}:
                                is_voice_note = msg_type == "voice" or bool(
                                    media_data.get("voice")
                                )
                                msg_type = "audio"
                        
                        elif msg_type == "interactive":
                            interactive = msg.get("interactive", {})
                            itype = interactive.get("type")
                            
                            if itype == "list_reply":
                                list_reply = interactive.get("list_reply", {})
                                # We send the Title to the chatbot so it matches the package name in natural language
                                text = list_reply.get("title")
                                # Optional: We could use list_reply.get("id") if we wanted to handle IDs
                            elif itype == "button_reply":
                                button_reply = interactive.get("button_reply", {})
                                text = button_reply.get("title")
                        
                        await self._process_inbound_message(
                            dest=dest,
                            src=src,
                            profile_name=profile_name,
                            text=text,
                            msg_type=msg_type,
                            media_url=media_url,
                            external_id=external_id,
                            caption=caption,
                            media_filename=media_filename,
                            media_content_type=media_content_type,
                            is_voice_note=is_voice_note,
                            provider_payload=msg,
                            background_tasks=background_tasks,
                        ) 
                        

        except Exception as e:
            logger.error(f"Error parsing Cloud API payload: {e}")

    async def handle_webhook(
        self,
        payload: Dict[str, Any],
        background_tasks: Optional[BackgroundTasks] = None,
    ) -> None:
        """Store the inbound message. A chatbot turn is queued after that store."""
        # 1. Detect Meta/Cloud API format (via Gupshup Pass-through)
        if payload.get("object") == "whatsapp_business_account":
            await self._handle_cloud_api_webhook(payload, background_tasks)
            return

        # 2. Legacy Gupshup Format
        event_type = payload.get("type")
        payload_data = payload.get("payload", {})
        
        if event_type == "message":
            dest = payload.get("destAddr") or payload_data.get("destination")
            src = payload.get("srcAddr") or payload_data.get("source")
            text = payload_data.get("text") or payload_data.get("body", {}).get("text")
            msg_type = payload_data.get("type")
            ext_id = payload.get("id") or payload_data.get("id")
            
            # Gupshup Legacy List Reply
            if msg_type == "list_reply":
                reply = payload_data.get("reply", {}) # Structure depends on Gupshup version
                # Often Gupshup sends the selected title as 'text' field already if type is text.
                # If type is list_reply, checks "title" or "id"
                text = payload_data.get("title") or payload_data.get("id")
            if msg_type == "button_reply":
                text = payload_data.get("title") or payload_data.get("id")
            
            profile_name = payload_data.get("sender", {}).get("name") or "Unknown"
            
            content_obj = payload_data.get("content")
            if not isinstance(content_obj, dict):
                content_obj = {}
            media_url = payload_data.get("url") or content_obj.get("url")
            caption = payload_data.get("caption") or content_obj.get("caption")
            media_filename = (
                payload_data.get("filename")
                or content_obj.get("filename")
                or payload_data.get("name")
            )
            media_content_type = (
                payload_data.get("contentType")
                or payload_data.get("content_type")
                or content_obj.get("contentType")
            )
            is_voice_note = False
            if (msg_type or "").lower() in {"audio", "voice"}:
                is_voice_note = (msg_type or "").lower() == "voice" or bool(
                    content_obj.get("voice") or payload_data.get("voice")
                )
                msg_type = "audio"
            
            await self._process_inbound_message(
                dest=dest, src=src, profile_name=profile_name,
                text=text, msg_type=msg_type, media_url=media_url,
                external_id=ext_id, caption=caption,
                media_filename=media_filename,
                media_content_type=media_content_type,
                is_voice_note=is_voice_note,
                provider_payload=payload,
                background_tasks=background_tasks,
            )
        
        elif event_type in ["message-event", "sent", "delivered", "read", "failed"]:
            external_id = payload.get("id") or payload_data.get("id")
            status = payload_data.get("type") or event_type
            
            if external_id:
                async with get_db_connection() as conn:
                    async with conn.cursor() as cur:
                        await cur.execute(
                            """
                            UPDATE whatsapp_messages
                            SET status = %s
                            WHERE external_id = %s
                            RETURNING tenant_id
                            """,
                            (status, external_id),
                        )
                        status_row = await cur.fetchone()
                        await conn.commit()
                    if status_row:
                        tenant_for_status = (
                            status_row["tenant_id"]
                            if isinstance(status_row, dict)
                            else status_row[0]
                        )
                        try:
                            await get_conversation_service().sync_message_status(
                                conn,
                                str(tenant_for_status),
                                external_id=str(external_id),
                                status=str(status),
                            )
                            await conn.commit()
                        except Exception as e:
                            logger.error(
                                "Failed to sync WhatsApp status to inbox: %s", e
                            )

    def _row_to_message(self, row: Any) -> WhatsAppMessage:
        """Map a DB row onto ``WhatsAppMessage`` (tolerate JSONB dict metadata)."""
        data = dict(row)
        meta = data.get("metadata_json")
        if isinstance(meta, dict):
            data["metadata_json"] = json.dumps(meta)
        return WhatsAppMessage(**data)

    async def get_history(self, tenant_id: str, customer_phone: str) -> List[WhatsAppMessage]:
        """Fetch message history for a customer (by phone)."""
        formatted_phone = format_phone_number(customer_phone) or customer_phone
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                # Find chat by customer_phone
                await cur.execute(
                    "SELECT id FROM whatsapp_chats WHERE tenant_id = %s AND customer_phone = %s",
                    (tenant_id, formatted_phone)
                )
                chat_row = await cur.fetchone()

                if not chat_row:
                    return []

                chat_id = chat_row['id']

                # Fetch messages
                await cur.execute(
                    """
                    SELECT id, tenant_id, chat_id, lead_id, direction, message_type, sender_type,
                           content, external_id, sender_id, status, created_at, metadata_json
                    FROM whatsapp_messages
                    WHERE chat_id = %s
                    ORDER BY created_at ASC
                    """,
                    (chat_id,)
                )
                rows = await cur.fetchall()

                return [self._row_to_message(row) for row in rows]

    async def get_history_by_lead(
        self,
        tenant_id: str,
        lead_id: UUID,
        *,
        days: int = 30,
        before: Optional[datetime] = None,
        limit: int = 50,
    ) -> List[WhatsAppMessage]:
        """Fetch WhatsApp messages linked to a CRM lead.

        Default: last ``days`` (capped to the cache window) — cached when eligible.
        ``before`` loads older messages from Postgres and is never cached.
        """
        cache = get_lead_cache()
        if days < 1:
            days = 1
        if days > 365:
            days = 365
        if limit < 1:
            limit = 1
        if limit > 200:
            limit = 200

        if before is not None:
            before_utc = before if before.tzinfo else before.replace(tzinfo=timezone.utc)
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT id, tenant_id, chat_id, lead_id, direction, message_type, sender_type,
                               content, external_id, sender_id, status, created_at, metadata_json
                        FROM whatsapp_messages
                        WHERE tenant_id = %s
                          AND lead_id = %s
                          AND created_at < %s
                        ORDER BY created_at DESC
                        LIMIT %s
                        """,
                        (tenant_id, lead_id, before_utc, limit),
                    )
                    rows = await cur.fetchall()
                    messages = [self._row_to_message(row) for row in rows]
                    messages.reverse()
                    return messages

        window_days = min(days, cache.message_window_days)
        if days <= cache.message_window_days:
            cached = await cache.get_section(
                tenant_id,
                lead_id,
                LeadCacheSection.WHATSAPP_RECENT,
            )
            if cached is not None:
                from backend.services.whatsapp.src.api.schemas import WhatsAppMessageResponse

                return [
                    WhatsAppMessageResponse.model_validate(item) for item in cached
                ]

        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, tenant_id, chat_id, lead_id, direction, message_type, sender_type,
                           content, external_id, sender_id, status, created_at, metadata_json
                    FROM whatsapp_messages
                    WHERE tenant_id = %s
                      AND lead_id = %s
                      AND created_at >= NOW() - (%s * INTERVAL '1 day')
                    ORDER BY created_at ASC
                    LIMIT %s
                    """,
                    (tenant_id, lead_id, window_days, cache.max_cached_messages),
                )
                rows = await cur.fetchall()
                messages = [self._row_to_message(row) for row in rows]

        if days <= cache.message_window_days:
            eligibility = await cache.load_eligibility(tenant_id, lead_id)
            if eligibility is not None and eligibility.is_eligible(cache.max_lead_age_days):
                from backend.services.whatsapp.src.api.schemas import WhatsAppMessageResponse

                await cache.set_section(
                    tenant_id,
                    lead_id,
                    LeadCacheSection.WHATSAPP_RECENT,
                    [
                        WhatsAppMessageResponse.model_validate(message).model_dump(mode="json")
                        for message in messages
                    ],
                )
        return messages

    async def get_chat_status(self, tenant_id: str, customer_phone: str) -> Dict[str, Any]:
        """Get chat status including chatbot active flag."""
        formatted_phone = format_phone_number(customer_phone) or customer_phone
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT is_chatbot_active FROM whatsapp_chats WHERE tenant_id = %s AND customer_phone = %s",
                    (tenant_id, formatted_phone)
                )
                row = await cur.fetchone()
                if not row:
                    return {"is_chatbot_active": False} # Default or not found
                return {"is_chatbot_active": row['is_chatbot_active']}

    async def update_chat_status(self, tenant_id: str, customer_phone: str, is_active: bool) -> Dict[str, Any]:
        """Turn this chat's bot on or off and set the matching conversation status.

        The qualification row is not changed. Turning the bot on resumes it.
        """
        formatted_phone = format_phone_number(customer_phone) or customer_phone
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE whatsapp_chats
                    SET is_chatbot_active = %s, updated_at = NOW()
                    WHERE tenant_id = %s AND customer_phone = %s
                    RETURNING is_chatbot_active
                    """,
                    (is_active, tenant_id, formatted_phone)
                )
                row = await cur.fetchone()
                if not row:
                    raise ValueError("Chat not found for customer phone")
                await cur.execute(
                    LOOKUP_CONVERSATION,
                    (tenant_id, formatted_phone),
                )
                conversation = await cur.fetchone()
                if conversation is not None:
                    new_status = conversation_status_after_toggle(
                        is_active,
                        conversation["status"],
                    )
                    if new_status is not None and new_status != conversation["status"]:
                        await cur.execute(
                            STATUS_UPDATE,
                            (new_status, conversation["id"], tenant_id),
                        )
                    if is_active:
                        await cur.execute(
                            WORKFLOW_RESUME,
                            (tenant_id, conversation["id"]),
                        )
                await conn.commit()
                return {"is_chatbot_active": row['is_chatbot_active']}

# Singleton instance
_whatsapp_service: Optional[WhatsAppService] = None

def get_whatsapp_service() -> WhatsAppService:
    """Get WhatsApp service singleton instance."""
    global _whatsapp_service
    if _whatsapp_service is None:
        _whatsapp_service = WhatsAppService()
    return _whatsapp_service

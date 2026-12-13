import json
from typing import Any, Dict, List, Optional, Union
from datetime import datetime
from urllib.parse import parse_qs, quote
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)

from backend.services.whatsapp.src.api import schemas
from backend.services.whatsapp.src.services.whatsapp_service import get_whatsapp_service, WhatsAppService
from backend.services.whatsapp.src.services.whatsapp_config_service import (
    default_webhook_callback_url,
    get_whatsapp_config_service,
    WhatsAppConfigService,
)
from backend.services.whatsapp.src.utils.chat_media import (
    MAX_ATTACHMENT_BYTES,
    attachment_message_type,
    sanitize_filename,
)
from backend.libs.common.logging import get_logger
from backend.libs.auth.permissions import UserRole, get_current_user, require_role

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/whatsapp", tags=["WhatsApp"])

# Connecting the channel stores the tenant's Gupshup secret and decides which
# number its customers reach, so it stays a tenant-admin action. Reads stay open
# to every signed-in role because the Inbox renders the channel status.
_TENANT_ADMIN = require_role(UserRole.ADMIN, UserRole.SUPERADMIN)


def _parse_send_metadata(raw: Optional[Any]) -> Optional[Dict[str, Any]]:
    """Parse optional JSON metadata from a WhatsApp send payload."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    if not str(raw).strip():
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


async def _parse_inbound_webhook_payload(request: Request) -> Union[dict, list, None]:
    """
    Parse WhatsApp / Gupshup webhook body.

    Gupshup often posts ``application/x-www-form-urlencoded`` with a ``payload``
    field containing JSON. Meta-style webhooks use ``application/json``.
    """
    raw = await request.body()
    content_type = (request.headers.get("content-type") or "").lower()
    if not raw:
        return None

    stripped = raw.lstrip()
    looks_json = stripped[:1] in (b"{", b"[")
    if looks_json or "application/json" in content_type:
        try:
            return json.loads(raw.decode("utf-8-sig"))
        except json.JSONDecodeError:
            pass

    if "multipart/form-data" in content_type:
        logger.error(
            "whatsapp.webhook.multipart_not_supported content_type=%s",
            content_type,
        )
        raise HTTPException(
            status_code=415,
            detail="multipart webhooks not supported; use JSON or urlencoded payload=",
        )

    if "application/x-www-form-urlencoded" in content_type or (
        not looks_json and "=" in raw.decode("utf-8", errors="replace")[:500]
    ):
        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
        qs = parse_qs(text, keep_blank_values=True)
        for key in ("payload", "response", "data"):
            if key in qs and qs[key]:
                blob = qs[key][0]
                try:
                    return json.loads(blob)
                except json.JSONDecodeError as exc:
                    logger.error(
                        "whatsapp.webhook.form_field_not_json key=%s err=%s preview=%s",
                        key,
                        exc,
                        (blob or "")[:300],
                    )
                    raise HTTPException(
                        status_code=400,
                        detail=f"Invalid JSON in form field {key}",
                    ) from exc

    logger.error(
        "whatsapp.webhook.unrecognized_body content_type=%s preview=%s",
        content_type,
        raw[:500].decode("utf-8", errors="replace"),
    )
    raise HTTPException(
        status_code=415,
        detail="Unsupported webhook body; expected JSON or form field payload",
    )

def _media_content_disposition(filename: str, *, inline: bool) -> str:
    """RFC 5987 disposition header so readable names survive the round trip."""
    safe_name = sanitize_filename(filename, fallback="attachment")
    mode = "inline" if inline else "attachment"
    encoded = quote(safe_name)
    return f"{mode}; filename=\"{encoded}\"; filename*=UTF-8''{encoded}"


def _mask_config_api_key(config: schemas.WhatsAppConfigResponse | Any) -> Any:
    """Mask api_key before returning config to clients."""
    if config is not None and getattr(config, "api_key", None):
        masked = str(config.api_key)
        config.api_key = (
            f"{'*' * max(0, len(masked) - 4)}{masked[-4:]}" if len(masked) > 4 else "****"
        )
    return config

@router.get("/health")
async def router_health():
    """Debug endpoint to verify router reachability."""
    return {"status": "ok", "router": "connected"}

@router.post("/config", response_model=schemas.WhatsAppConfigResponse)
async def save_config(
    data: schemas.WhatsAppConfigBase,
    config_service: WhatsAppConfigService = Depends(get_whatsapp_config_service),
    current_user: dict = Depends(_TENANT_ADMIN),
):
    """Create or update the tenant's Gupshup credentials.

    Only the fields in the body are written: a blank ``api_key`` keeps the
    stored secret, and an omitted ``is_chatbot_enabled`` keeps its current
    value. Requires the tenant admin role.
    """
    try:
        payload = data.model_dump(exclude_none=True)
        config = await config_service.save_config(current_user["tenant_id"], payload)
        return _mask_config_api_key(config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/config/webhook-url")
async def get_config_webhook_url(
    current_user: dict = Depends(get_current_user),
):
    """Callback URL to register in the Gupshup console.

    Returned before a config exists so the form can show what to paste into
    Gupshup on the very first save. Readable by every signed-in role: it is a
    public route, not a secret.
    """
    return {"webhook_url": default_webhook_callback_url()}


@router.get("/config", response_model=Optional[schemas.WhatsAppConfigResponse])
async def get_config(
    config_service: WhatsAppConfigService = Depends(get_whatsapp_config_service),
    current_user: dict = Depends(get_current_user)
):
    """Fetch WhatsApp configuration for the tenant (``null`` when not yet saved)."""
    config = await config_service.get_config(current_user["tenant_id"])
    if not config:
        return None
    return _mask_config_api_key(config)

@router.post("/send", response_model=schemas.WhatsAppMessageResponse)
async def send_message(
    payload: schemas.WhatsAppMessageSend,
    current_user: dict = Depends(get_current_user),
    service: WhatsAppService = Depends(get_whatsapp_service)
):
    """Send a WhatsApp message."""
    try:
        return await service.send_message(
            tenant_id=current_user["tenant_id"],
            customer_phone=payload.customer_phone,
            content=payload.content,
            message_type=payload.message_type,
            sender_type=payload.sender_type,
            sender_id=UUID(current_user["id"]) if current_user.get("id") else None,
            template_id=payload.template_id,
            template_params=payload.template_params,
            media_url=payload.media_url,
            caption=payload.caption,
            metadata=_parse_send_metadata(payload.metadata_json),
            lead_id=payload.lead_id,
            filename=payload.filename,
        )
    except Exception as e:
        logger.error(f"Error sending WhatsApp message: {e}")
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/upload")
async def upload_media(
    file: UploadFile = File(...),
    lead_id: Optional[str] = Form(None),
    current_user: dict = Depends(get_current_user),
    service: WhatsAppService = Depends(get_whatsapp_service)
):
    """Upload a chat attachment (image / PDF / Word / Excel / CSV) to storage.

    The bytes land in the tenant's media bucket; the returned proxy ``url`` is
    what the inbox echoes back when the message is sent.
    """
    try:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Empty file")
        original_name = file.filename or "uploaded_file"
        content_type = file.content_type or "application/octet-stream"
        relative_path, _, stored_content_type, display_name = await service.upload_media(
            tenant_id=current_user["tenant_id"],
            content=content,
            filename=original_name,
            content_type=content_type,
            lead_id=UUID(lead_id) if lead_id else None
        )
        
        # Construct proxy URL for CRM display + Gupshup (via public gateway)
        safe_path = "/".join(quote(part) for part in relative_path.split("/"))
        proxy_url = f"/api/v1/whatsapp/media/{safe_path}"
        return {
            "url": proxy_url,
            "filename": display_name,
            "storage_filename": safe_path.rsplit("/", 1)[-1] or display_name,
            "content_type": stored_content_type or content_type,
            "size_bytes": len(content),
            "message_type": attachment_message_type(display_name, stored_content_type),
            "max_size_bytes": MAX_ATTACHMENT_BYTES,
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.error(f"Error uploading media: {e}")
        raise HTTPException(status_code=400, detail=str(e) or "Upload failed")


@router.get(
    "/media/{file_path:path}",
    status_code=200,
    summary="Get media file",
    description="Get media file via proxy"
)
async def get_media(
    file_path: str,
    download: bool = Query(
        False, description="Force a download instead of an inline preview"
    ),
    filename: Optional[str] = Query(
        None, description="Readable name used for the download header"
    ),
):
    """
    Get media file stream.
    Proxies the file from storage to bypass CORS/restrictions.
    """
    try:
        from fastapi.responses import StreamingResponse
        from backend.libs.common.media_handler import get_media_handler
        
        media_handler = get_media_handler()
        
        # Clean up path
        clean_path = file_path.lstrip('/')
        download_name = filename or clean_path.rsplit("/", 1)[-1] or "attachment"
        headers = {
            "Content-Disposition": _media_content_disposition(
                download_name, inline=not download
            ),
            "Cache-Control": "private, max-age=300",
        }
        
        try:
            file_stream, content_type, file_size = media_handler.get_file_stream(clean_path)
            
            return StreamingResponse(
                file_stream,
                media_type=content_type,
                headers=headers,
            )
        except Exception as e:
            # Try adding uploads/ prefix if missing, as fallback
            if not clean_path.startswith("uploads/"):
                try:
                    fallback_path = f"uploads/{clean_path}"
                    file_stream, content_type, file_size = media_handler.get_file_stream(fallback_path)
                    return StreamingResponse(
                        file_stream,
                        media_type=content_type,
                        headers=headers,
                    )
                except Exception:
                    pass
            raise e

    except Exception as e:
        logger.error(f"Error serving media {file_path}: {e}")
        raise HTTPException(status_code=404, detail="Media not found")

@router.get(
    "/by-lead/{lead_id}/messages",
    response_model=List[schemas.WhatsAppMessageResponse],
    summary="List WhatsApp messages for a lead",
    description=(
        "Returns messages linked to ``lead_id`` (default last 30 days, cached when eligible). "
        "Pass ``before`` to load older messages from the database."
    ),
)
async def get_history_by_lead(
    lead_id: UUID,
    days: int = Query(30, ge=1, le=365, description="Lookback window in days"),
    before: Optional[datetime] = Query(
        None,
        description="ISO timestamp — return messages older than this (not cached)",
    ),
    limit: int = Query(50, ge=1, le=200, description="Page size when using before"),
    current_user: dict = Depends(get_current_user),
    service: WhatsAppService = Depends(get_whatsapp_service),
):
    """Get WhatsApp message history for a CRM lead."""
    try:
        return await service.get_history_by_lead(
            current_user["tenant_id"],
            lead_id,
            days=days,
            before=before,
            limit=limit,
        )
    except Exception as e:
        logger.error(
            "Error fetching whatsapp history for lead %s: %s",
            lead_id,
            e,
            exc_info=True,
        )
        raise HTTPException(status_code=500, detail="Internal Server Error fetching history")


@router.get("/history/{customer_phone}", response_model=List[schemas.WhatsAppMessageResponse])
async def get_history(
    customer_phone: str,
    current_user: dict = Depends(get_current_user),
    service: WhatsAppService = Depends(get_whatsapp_service)
):
    """Get chat history for a specific customer (by phone number)."""
    try:
        return await service.get_history(current_user["tenant_id"], customer_phone)
    except Exception as e:
        logger.error(f"Error fetching whatsapp history for {customer_phone}: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal Server Error fetching history")


@router.get("/chat/{customer_phone}/status")
async def get_chat_status(
    customer_phone: str,
    current_user: dict = Depends(get_current_user),
    service: WhatsAppService = Depends(get_whatsapp_service)
):
    """Get chat status (is_chatbot_active)."""
    try:
        return await service.get_chat_status(current_user["tenant_id"], customer_phone)
    except Exception as e:
        logger.error(f"Error fetching chat status for {customer_phone}: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch status")


@router.patch("/chat/{customer_phone}/status")
async def update_chat_status(
    customer_phone: str,
    status: schemas.ChatStatusUpdate,
    current_user: dict = Depends(get_current_user),
    service: WhatsAppService = Depends(get_whatsapp_service)
):
    """Update chat status (is_chatbot_active)."""
    try:
        return await service.update_chat_status(current_user["tenant_id"], customer_phone, status.is_active)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error updating chat status for {customer_phone}: {e}")
        raise HTTPException(status_code=500, detail="Failed to update status")

@router.get(
    "/webhook",
    summary="Gupshup webhook verification",
    description="Responds to Gupshup GET verification ping so the callback URL can be registered.",
)
async def gupshup_webhook_verify(request: Request) -> Response:
    """
    Gupshup sends a GET request to verify the callback URL is reachable.

    Docs require HTTP 2xx with an **empty** body (JSON bodies can fail registration).
    """
    return Response(status_code=200)


@router.post("/webhook")
async def gupshup_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    service: WhatsAppService = Depends(get_whatsapp_service),
) -> Response:
    """Store the inbound message, ack, then run a chatbot turn in the background.

    The model call is not part of the response. Gupshup receives the empty 200
    before a slow turn can hold the provider retry window.
    """
    payload = await _parse_inbound_webhook_payload(request)
    if payload is None:
        return Response(status_code=200)

    if isinstance(payload, list):
        for item in payload:
            await service.handle_webhook(item, background_tasks)
    else:
        await service.handle_webhook(payload, background_tasks)
    return Response(status_code=200)


whatsapp_service_router = router

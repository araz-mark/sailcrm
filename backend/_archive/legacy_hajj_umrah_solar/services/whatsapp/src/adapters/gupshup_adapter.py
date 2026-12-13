import httpx
import json
from typing import Optional, Dict, Any, List
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)


class GupshupAdapter:
    """Adapter for interacting with Gupshup.io WhatsApp Business API."""
    
    BASE_URL = "https://api.gupshup.io/wa/api/v1"

    def __init__(self, api_key: str, app_name: str):
        self.api_key = api_key
        self.app_name = app_name
    async def _send_request(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Helper to send requests to Gupshup."""
        url = f"{self.BASE_URL}/msg"
        headers = {
            "apikey": self.api_key,
            "Content-Type": "application/x-www-form-urlencoded"
        }

        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(url, data=payload, headers=headers)
                if response.is_error:
                    logger.error(
                        "whatsapp.outbound.gupshup_error status=%s body_preview=%s",
                        response.status_code,
                        (response.text or "")[:500],
                    )
                response.raise_for_status()
                return response.json()
            except Exception as e:
                logger.error("whatsapp.outbound.gupshup_failed err=%s", e)
                raise

    async def send_text_message(self, to: str, source: str, message: str) -> Dict[str, Any]:
        """Send a plain text message."""
        payload = {
            "channel": "whatsapp",
            "source": source,
            "destination": to,
            "message": json.dumps({"type": "text", "text": message}),
            "src.name": self.app_name
        }
        return await self._send_request(payload)

    async def send_media_message(
        self, 
        to: str, 
        source: str, 
        media_type: str, 
        media_url: str, 
        caption: Optional[str] = None,
        filename: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Send a media message (image, file/document, audio).

        Gupshup session payloads differ by type:
        - image → ``originalUrl`` + ``previewUrl``
        - file → ``url`` + ``filename``
        - audio → ``url`` (ogg opus / mp3 / aac / mp4 / amr)
        """
        normalized = (media_type or "").strip().lower()
        if normalized == "image":
            message_obj: Dict[str, Any] = {
                "type": "image",
                "originalUrl": media_url,
                "previewUrl": media_url,
            }
        elif normalized in {"file", "document"}:
            message_obj = {
                "type": "file",
                "url": media_url,
                "filename": (filename or "document").strip() or "document",
            }
        elif normalized in {"audio", "voice"}:
            message_obj = {
                "type": "audio",
                "url": media_url,
            }
        else:
            raise ValueError(f"Unsupported media_type for Gupshup: {media_type}")

        if caption and normalized not in {"audio", "voice"}:
            message_obj["caption"] = caption
            
        payload = {
            "channel": "whatsapp",
            "source": source,
            "destination": to,
            "message": json.dumps(message_obj),
            "src.name": self.app_name
        }
        return await self._send_request(payload)

    async def send_template_message(
        self, 
        to: str, 
        source: str, 
        template_id: str, 
        params: List[str]
    ) -> Dict[str, Any]:
        """Send a template message."""
        # Gupshup template format
        message_obj = {
            "type": "template",
            "template": {
                "id": template_id,
                "params": params
            }
        }
        
        payload = {
            "channel": "whatsapp",
            "source": source,
            "destination": to,
            "message": json.dumps(message_obj),
            "src.name": self.app_name
        }
        return await self._send_request(payload)

    async def verify_webhook(self, token: str) -> bool:
        """Gupshup might require a verification step for webhooks."""
        # Standard implementation for Gupshup webhook verification if needed
        return True

    async def send_interactive_list(
        self,
        to: str,
        source: str,
        body_text: str,
        button_text: str,
        list_title: str,
        sections: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Send an interactive list message.
        
        :param to: Destination phone number
        :param source: Source phone number
        :param body_text: Main text of the message
        :param button_text: Text on the button that opens the list (e.g. "View Packages")
        :param list_title: Title of the menu when opened
        :param sections: List of sections. Each section has 'title' and 'rows'.
                         Each row has 'id', 'title', and optional 'description'.
        """
        # Construct Gupshup List Payload
        # Gupshup generic template for list:
        # { "type": "list", "title": "...", "body": "...", "globalButtons": [...], "items": [...] }
        # Note: Gupshup API formats might vary slightly based on version, but typically:
        
        msg_payload = {
            "type": "list",
            "title": list_title,
            "body": body_text,
            "globalButtons": [
                {
                    "type": "text",
                    "title": button_text
                }
            ],
            "items": []
        }

        # Transform sections to Gupshup 'items' format
        for section in sections:
            item = {
                "title": section.get("title", "Options"),
                "subtitle": "",
                "options": []
            }
            for row in section.get("rows", []):
                opt = {
                    "type": "text",
                    "title": row.get("title", "")[:24], # WhatsApp limit 24 chars for title in list? Check limits.
                    # Actually Gupshup maps 'title' to row title. 
                    # row['id'] is widely used for postback
                }
                if row.get("description"):
                    opt["description"] = row.get("description", "")[:72] # Limit
                if row.get("id"):
                    opt["postbackText"] = row.get("id") # ID sent back on selection
                
                item["options"].append(opt)
            
            msg_payload["items"].append(item)

        payload = {
            "channel": "whatsapp",
            "source": source,
            "destination": to,
            "message": json.dumps(msg_payload),
            "src.name": self.app_name
        }
        
        return await self._send_request(payload)

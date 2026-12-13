import json
import re
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
from uuid import UUID
from datetime import datetime
from enum import Enum

class MessageDirection(str, Enum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"

class MessageType(str, Enum):
    TEXT = "text"
    IMAGE = "image"
    DOCUMENT = "document"
    AUDIO = "audio"  # Includes WhatsApp voice notes
    VIDEO = "video"
    TEMPLATE = "template"
    INTERACTIVE = "interactive"

class SenderType(str, Enum):
    CUSTOMER = "customer"
    AGENT = "agent"
    BOT = "bot"
    SYSTEM = "system"

class WhatsAppConfigBase(BaseModel):
    """Gupshup credentials written from Settings → Integrations → WhatsApp.

    Every field is optional so an edit can send only what the user changed:
    the service keeps the stored secret when ``api_key`` is blank and leaves
    any omitted column untouched.
    """

    app_id: Optional[str] = None
    api_key: Optional[str] = None
    phone_number: Optional[str] = None
    waba_id: Optional[str] = None
    webhook_url: Optional[str] = None
    is_chatbot_enabled: Optional[bool] = Field(
        None,
        description="Tenant master switch for AI replies; omitted means unchanged",
    )
    settings: Optional[Dict[str, Any]] = None

    @validator("phone_number")
    def normalize_phone_number(cls, value: Optional[str]) -> Optional[str]:
        """Store the business number as digits.

        Gupshup delivers inbound messages to ``destAddr`` as a bare country
        code plus number (``923001234567``) and resolves the tenant by that
        value, so the separators a user types must not reach the table.
        """
        if value is None:
            return None
        digits = re.sub(r"\D", "", str(value))
        return digits or None

class WhatsAppConfigCreate(WhatsAppConfigBase):
    tenant_id: str

class WhatsAppConfigResponse(WhatsAppConfigBase):
    id: UUID
    tenant_id: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class WhatsAppMessageBase(BaseModel):
    content: str
    message_type: MessageType = MessageType.TEXT
    sender_type: SenderType = SenderType.AGENT
    metadata_json: Optional[str] = None

class WhatsAppMessageSend(WhatsAppMessageBase):
    customer_phone: str
    lead_id: Optional[UUID] = None
    template_id: Optional[str] = None
    template_params: Optional[List[str]] = None
    media_url: Optional[str] = None
    caption: Optional[str] = None
    filename: Optional[str] = Field(None, description="Original filename for document sends")

class WhatsAppMessageResponse(WhatsAppMessageBase):
    id: UUID
    chat_id: UUID
    lead_id: Optional[UUID] = None

    @validator("message_type", "sender_type", "direction", pre=True, check_fields=False)
    def lowercase_enums(cls, v):
        if isinstance(v, str):
            return v.lower()
        return v

    @validator("metadata_json", pre=True, always=False)
    def stringify_metadata(cls, v):
        """DB JSONB may return a dict; API clients expect a JSON string or null."""
        if v is None or isinstance(v, str):
            return v
        if isinstance(v, dict):
            return json.dumps(v)
        return v

    direction: MessageDirection
    external_id: Optional[str] = None
    status: str
    created_at: datetime
    sender_id: Optional[UUID] = None

    class Config:
        from_attributes = True

class WhatsAppChatResponse(BaseModel):
    id: UUID
    tenant_id: str
    lead_id: Optional[UUID] = None
    customer_phone: str
    customer_name: Optional[str] = None
    status: str
    is_chatbot_active: bool = True
    last_message_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True

class GupshupWebhookPayload(BaseModel):
    """Payload received from Gupshup webhooks."""
    externalId: Optional[str] = None
    destAddr: Optional[str] = None
    srcAddr: Optional[str] = None
    text: Optional[str] = None
    type: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
    timestamp: Optional[int] = None

class ChatStatusUpdate(BaseModel):
    is_active: bool

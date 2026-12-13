from sqlalchemy import Column, String, Text, Enum, ForeignKey, JSON
from sqlalchemy.dialects.postgresql import UUID
from .base import BaseModel
import enum

class MessageDirection(enum.Enum):
    INBOUND = "inbound"  # Customer to Tenant
    OUTBOUND = "outbound" # Tenant to Customer

class MessageType(enum.Enum):
    TEXT = "text"
    IMAGE = "image"
    DOCUMENT = "document"
    AUDIO = "audio"  # Includes WhatsApp voice notes (Gupshup type=audio)
    VIDEO = "video"
    TEMPLATE = "template"
    INTERACTIVE = "interactive"

class SenderType(enum.Enum):
    CUSTOMER = "customer"
    AGENT = "agent"
    BOT = "bot"
    SYSTEM = "system"

class WhatsAppMessage(BaseModel):
    """Model for individual WhatsApp messages."""
    __tablename__ = 'whatsapp_messages'
    
    tenant_id = Column(String(50), nullable=False)
    chat_id = Column(UUID(as_uuid=True), ForeignKey('whatsapp_chats.id'), nullable=False)
    lead_id = Column(UUID(as_uuid=True), ForeignKey('leads.id'), nullable=True)
    direction = Column(Enum(MessageDirection), nullable=False)
    message_type = Column(Enum(MessageType), default=MessageType.TEXT)
    sender_type = Column(Enum(SenderType), nullable=False)
    content = Column(Text, nullable=False)
    external_id = Column(String(255), nullable=True) # Gupshup Message ID
    status = Column(String(20), default='sent') # sent, delivered, read, failed
    metadata_json = Column(JSON, nullable=True) # Additional Gupshup metadata
    sender_id = Column(UUID(as_uuid=True), nullable=True) # Local system User ID if OUTBOUND

    __table_args__ = (
        {'extend_existing': True}
    )

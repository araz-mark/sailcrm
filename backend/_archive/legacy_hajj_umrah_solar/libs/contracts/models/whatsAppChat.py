from sqlalchemy import Column, String, JSON, ForeignKey, Boolean
from sqlalchemy.dialects.postgresql import UUID
from .base import BaseModel

class WhatsAppConfig(BaseModel):
    """Model for tenant-specific Gupshup credentials."""
    __tablename__ = 'whatsapp_configs'
    
    tenant_id = Column(String(50), unique=True, nullable=False)
    app_id = Column(String(100), nullable=True)
    api_key = Column(String(255), nullable=False)
    phone_number = Column(String(20), nullable=False)  # WABA phone number
    waba_id = Column(String(100), nullable=True)
    webhook_url = Column(String(255), nullable=True)  # Verification URL
    is_chatbot_enabled = Column(Boolean, default=False) # Master switch for tenant
    settings = Column(JSON, default={}, nullable=True) # For any additional vendor settings

class WhatsAppChat(BaseModel):
    """Model for tracking a conversation between a tenant and a customer."""
    __tablename__ = 'whatsapp_chats'
    
    tenant_id = Column(String(50), nullable=False)
    lead_id = Column(UUID(as_uuid=True), nullable=True) # Link to local Lead if exists
    session_id = Column(String(128), nullable=False)  # Strix session id (wa:{phone})
    conversation_id = Column(UUID(as_uuid=True), nullable=True)  # FK to conversations.id
    customer_phone = Column(String(20), nullable=False)
    customer_name = Column(String(255), nullable=True)
    status = Column(String(20), default='active')  # active, closed
    is_chatbot_active = Column(Boolean, default=True) # per-chat bot status (handover)
    last_message_at = Column(BaseModel.updated_at.type, nullable=True)

    __table_args__ = (
        {'extend_existing': True}
    )

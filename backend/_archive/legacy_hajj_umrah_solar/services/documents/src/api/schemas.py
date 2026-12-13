"""Pydantic I/O models for the documents service."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ClientDocumentType(str, Enum):
    """Supported client document categories."""

    PASSPORT = "passport"
    CNIC = "cnic"
    MAKKAH_HOTEL_BOOKING = "makkah_hotel_booking"
    MADINAH_HOTEL_BOOKING = "madinah_hotel_booking"
    TRANSPORT_BOOKING = "transport_booking"
    ZIYARAT_BOOKING = "ziyarat_booking"
    FLIGHT_ITINERARY = "flight_itinerary"
    QUOTATION = "quotation"
    INVOICE = "invoice"
    RECEIPT = "receipt"
    VOUCHER = "voucher"
    PAYMENT_PROOF = "payment_proof"
    OTHER = "other"


class ClientDocumentResponse(BaseModel):
    """Client document metadata returned to CRM users."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(..., description="Document UUID")
    tenant_id: str = Field(..., description="Tenant identifier")
    lead_id: UUID = Field(..., description="Linked lead UUID")
    title: Optional[str] = Field(None, description="Display title")
    filename: str = Field(..., description="Stored filename")
    storage_key: str = Field(..., description="Supabase Storage object key")
    mime_type: str = Field(..., description="MIME type")
    size_bytes: int = Field(..., description="File size in bytes")
    document_type: ClientDocumentType = Field(..., description="Document category")
    uploaded_by: Optional[UUID] = Field(None, description="Uploader user id")
    created_at: datetime = Field(..., description="Created timestamp")
    updated_at: datetime = Field(..., description="Updated timestamp")


class ListClientDocumentsResponse(BaseModel):
    """Paginated client documents list."""

    documents: List[ClientDocumentResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total documents for the filter")
    page: int = Field(..., description="Current page (1-based)")
    page_size: int = Field(..., description="Page size")


class DocumentViewUrlResponse(BaseModel):
    """Short-lived signed URL for viewing a stored document."""

    url: str = Field(..., description="Signed GET URL")
    expires_in_seconds: int = Field(..., description="URL lifetime in seconds")
    mime_type: str = Field(..., description="MIME type")
    filename: str = Field(..., description="Original filename")


class UpdateClientDocumentRequest(BaseModel):
    """Partial update for client document metadata."""

    title: Optional[str] = Field(
        None,
        description="Display title for support references (empty clears to filename)",
        max_length=255,
    )


class DeleteClientDocumentResponse(BaseModel):
    """Delete confirmation."""

    message: str = Field(default="Document deleted successfully")
    document_id: UUID = Field(..., description="Deleted document id")

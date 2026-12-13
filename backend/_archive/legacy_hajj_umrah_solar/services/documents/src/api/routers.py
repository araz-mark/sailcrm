"""HTTP routes for client documents."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from backend.libs.auth.permissions import get_current_user, require_lead_collaborator
from backend.libs.common.exceptions import BusinessLogicException, ErrorCode
from backend.libs.common.logging import get_logger
from backend.services.documents.src.api.schemas import (
    ClientDocumentResponse,
    ClientDocumentType,
    DeleteClientDocumentResponse,
    DocumentViewUrlResponse,
    ListClientDocumentsResponse,
    UpdateClientDocumentRequest,
)
from backend.services.documents.src.services.documents_service import get_documents_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"], redirect_slashes=False)

_DOCUMENTS_ACCESS = require_lead_collaborator()


@router.post(
    "",
    response_model=ClientDocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload client document",
    description="Upload a client document to Supabase Storage and save metadata.",
)
async def upload_client_document(
    lead_id: UUID = Form(..., description="Lead this document belongs to"),
    document_type: ClientDocumentType = Form(
        default=ClientDocumentType.OTHER,
        description="Document category",
    ),
    title: Optional[str] = Form(None, description="Optional display title"),
    file: UploadFile = File(..., description="Document file"),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_DOCUMENTS_ACCESS),
) -> ClientDocumentResponse:
    """Upload a document for a lead."""
    try:
        uploaded_by = UUID(current_user["user_id"])
        return await get_documents_service().upload_document(
            tenant_id=current_user["tenant_id"],
            lead_id=lead_id,
            file=file,
            document_type=document_type,
            title=title,
            uploaded_by=uploaded_by,
        )
    except BusinessLogicException as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if exc.error_code == ErrorCode.RESOURCE_NOT_FOUND
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=exc.to_dict()) from exc
    except Exception as exc:
        logger.error("Error uploading client document: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to upload client document",
            },
        ) from exc


@router.get(
    "",
    response_model=ListClientDocumentsResponse,
    summary="List client documents",
    description="List documents for a lead.",
)
@router.get(
    "/",
    response_model=ListClientDocumentsResponse,
    include_in_schema=False,
)
async def list_client_documents(
    lead_id: UUID = Query(..., description="Lead to list documents for"),
    document_type: Optional[ClientDocumentType] = Query(
        None,
        description="Filter by document type",
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_DOCUMENTS_ACCESS),
) -> ListClientDocumentsResponse:
    """List documents for a lead."""
    try:
        return await get_documents_service().list_documents(
            tenant_id=current_user["tenant_id"],
            lead_id=lead_id,
            document_type=document_type,
            page=page,
            page_size=page_size,
        )
    except BusinessLogicException as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=exc.to_dict(),
        ) from exc
    except Exception as exc:
        logger.error("Error listing client documents: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to list client documents",
            },
        ) from exc


@router.get(
    "/{document_id}",
    response_model=ClientDocumentResponse,
    summary="Get client document",
    description="Fetch document metadata by id.",
)
async def get_client_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_DOCUMENTS_ACCESS),
) -> ClientDocumentResponse:
    """Fetch document metadata."""
    document = await get_documents_service().get_document(
        tenant_id=current_user["tenant_id"],
        document_id=document_id,
    )
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": "Document not found",
                "error_code": ErrorCode.RESOURCE_NOT_FOUND.value,
            },
        )
    return document


@router.patch(
    "/{document_id}",
    response_model=ClientDocumentResponse,
    summary="Update client document",
    description="Update display metadata such as the document title.",
)
async def update_client_document(
    document_id: str,
    payload: UpdateClientDocumentRequest,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_DOCUMENTS_ACCESS),
) -> ClientDocumentResponse:
    """Update document display title."""
    try:
        return await get_documents_service().update_document_title(
            tenant_id=current_user["tenant_id"],
            document_id=document_id,
            title=payload.title,
        )
    except BusinessLogicException as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if exc.error_code == ErrorCode.RESOURCE_NOT_FOUND
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=exc.to_dict()) from exc
    except Exception as exc:
        logger.error(
            "Error updating client document %s: %s",
            document_id,
            exc,
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to update client document",
            },
        ) from exc


@router.get(
    "/{document_id}/view-url",
    response_model=DocumentViewUrlResponse,
    summary="Get document view URL",
    description="Return a short-lived signed URL for viewing the stored file.",
)
async def get_client_document_view_url(
    document_id: str,
    expires_seconds: Optional[int] = Query(
        None,
        ge=60,
        le=86400,
        description="Signed URL lifetime in seconds",
    ),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_DOCUMENTS_ACCESS),
) -> DocumentViewUrlResponse:
    """Return a signed view URL."""
    try:
        return await get_documents_service().get_view_url(
            tenant_id=current_user["tenant_id"],
            document_id=document_id,
            expires_seconds=expires_seconds,
        )
    except BusinessLogicException as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if exc.error_code == ErrorCode.RESOURCE_NOT_FOUND
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=exc.to_dict()) from exc
    except Exception as exc:
        logger.error(
            "Error creating document view URL %s: %s",
            document_id,
            exc,
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to create document view URL",
            },
        ) from exc


@router.delete(
    "/{document_id}",
    response_model=DeleteClientDocumentResponse,
    summary="Delete client document",
    description="Delete document metadata and remove the file from Supabase Storage.",
)
async def delete_client_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_DOCUMENTS_ACCESS),
) -> DeleteClientDocumentResponse:
    """Delete a document."""
    try:
        deleted_id = await get_documents_service().delete_document(
            tenant_id=current_user["tenant_id"],
            document_id=document_id,
        )
        return DeleteClientDocumentResponse(document_id=deleted_id)
    except BusinessLogicException as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=exc.to_dict(),
        ) from exc
    except Exception as exc:
        logger.error("Error deleting client document %s: %s", document_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "Internal server error",
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": "Failed to delete client document",
            },
        ) from exc

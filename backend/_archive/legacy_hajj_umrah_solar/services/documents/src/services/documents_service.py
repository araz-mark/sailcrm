"""Business logic for tenant client documents."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID, uuid4

from fastapi import UploadFile

from backend.libs.cache.lead_cache import get_lead_cache
from backend.libs.cache.lead_cache_keys import LeadCacheSection
from backend.libs.common.exceptions import (
    BusinessLogicException,
    DatabaseException,
    ErrorCode,
)
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.documents.src.adapters.supabase_storage_adapter import (
    build_storage_key,
    get_supabase_storage_adapter,
    parse_storage_key,
)
from backend.services.documents.src.api.schemas import (
    ClientDocumentResponse,
    ClientDocumentType,
    DocumentViewUrlResponse,
    ListClientDocumentsResponse,
)

logger = get_logger(__name__)


class DocumentsService:
    """CRUD and storage operations for client documents."""

    def __init__(self) -> None:
        self._storage = get_supabase_storage_adapter()

    def _row_to_response(self, row: dict) -> ClientDocumentResponse:
        return ClientDocumentResponse(
            id=row["id"],
            tenant_id=row["tenant_id"],
            lead_id=row["lead_id"],
            title=row.get("title"),
            filename=row["filename"],
            storage_key=row["storage_key"],
            mime_type=row["mime_type"],
            size_bytes=int(row["size_bytes"]),
            document_type=ClientDocumentType(row["document_type"]),
            uploaded_by=row.get("uploaded_by"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def _validate_lead(self, cur, tenant_id: str, lead_id: UUID) -> None:
        await cur.execute(
            """
            SELECT id FROM leads
            WHERE id = %s AND tenant_id = %s
            LIMIT 1
            """,
            (lead_id, tenant_id),
        )
        if not await cur.fetchone():
            raise BusinessLogicException(
                f"Lead {lead_id} not found",
                error_code=ErrorCode.RESOURCE_NOT_FOUND,
            )

    def _assert_storage_key_belongs_to_tenant(
        self,
        tenant_id: str,
        storage_key: str,
        *,
        lead_id: Optional[UUID] = None,
        document_id: Optional[UUID] = None,
    ) -> None:
        parsed = parse_storage_key(storage_key)
        if not parsed:
            raise BusinessLogicException(
                "Invalid document storage key",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        if parsed["tenant_id"] != tenant_id:
            raise BusinessLogicException(
                "Document storage key does not belong to this tenant",
                error_code=ErrorCode.TENANT_ISOLATION_VIOLATION,
            )
        if lead_id is not None and parsed["lead_id"] != str(lead_id):
            raise BusinessLogicException(
                "Document storage key does not belong to this lead",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        if document_id is not None and parsed["document_id"] != str(document_id):
            raise BusinessLogicException(
                "Document storage key does not match document id",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

    async def upload_document(
        self,
        tenant_id: str,
        *,
        lead_id: UUID,
        file: UploadFile,
        document_type: ClientDocumentType,
        title: Optional[str] = None,
        uploaded_by: Optional[UUID] = None,
    ) -> ClientDocumentResponse:
        """Upload a file to Supabase Storage and persist metadata."""
        original_filename = file.filename or "upload"
        content = await file.read()
        return await self.upload_document_bytes(
            tenant_id,
            lead_id=lead_id,
            content=content,
            filename=original_filename,
            content_type=file.content_type,
            document_type=document_type,
            title=title,
            uploaded_by=uploaded_by,
        )

    async def upload_document_bytes(
        self,
        tenant_id: str,
        *,
        lead_id: UUID,
        content: bytes,
        filename: str,
        content_type: Optional[str] = None,
        document_type: ClientDocumentType = ClientDocumentType.OTHER,
        title: Optional[str] = None,
        uploaded_by: Optional[UUID] = None,
    ) -> ClientDocumentResponse:
        """
        Persist raw file bytes as a lead client document.

        Used by the CRM upload API and by WhatsApp inbound media mirroring.
        """
        original_filename = (filename or "upload").strip() or "upload"
        size_bytes = len(content)
        if size_bytes <= 0:
            raise BusinessLogicException(
                "Empty file",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        _, mime_type = self._storage.validate_upload(
            original_filename,
            content_type,
            size_bytes,
        )

        stored_filename = self._storage.generate_unique_filename(original_filename)
        document_id = uuid4()
        storage_key = build_storage_key(
            tenant_id,
            str(lead_id),
            str(document_id),
            stored_filename,
        )

        await self._storage.upload_bytes(
            storage_key=storage_key,
            content=content,
            content_type=mime_type,
        )

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await self._validate_lead(cur, tenant_id, lead_id)
                    now = datetime.now(timezone.utc)
                    clean_title = title.strip() if title and title.strip() else None

                    await cur.execute(
                        """
                        INSERT INTO client_documents (
                            id, tenant_id, lead_id, title, filename, storage_key,
                            mime_type, size_bytes, document_type,
                            uploaded_by, created_at, updated_at
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s,
                            %s, %s, %s,
                            %s, %s, %s
                        )
                        RETURNING id, tenant_id, lead_id, title, filename, storage_key,
                                  mime_type, size_bytes, document_type,
                                  uploaded_by, created_at, updated_at
                        """,
                        (
                            document_id,
                            tenant_id,
                            lead_id,
                            clean_title,
                            stored_filename,
                            storage_key,
                            mime_type,
                            size_bytes,
                            document_type.value,
                            uploaded_by,
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
                    await conn.commit()
                    created = self._row_to_response(row)
            await self._invalidate_documents(tenant_id, lead_id)
            return created
        except Exception as exc:
            try:
                await self._storage.delete_object(storage_key)
            except Exception as cleanup_exc:
                logger.warning(
                    "Failed to clean up storage object %s after DB error: %s",
                    storage_key,
                    cleanup_exc,
                )
            if isinstance(exc, BusinessLogicException):
                raise
            logger.error("Error saving client document metadata: %s", exc, exc_info=True)
            raise DatabaseException(f"Failed to save client document: {exc}") from exc

    async def _cache_documents_if_eligible(
        self,
        tenant_id: str,
        lead_id: UUID,
        payload: ListClientDocumentsResponse,
    ) -> None:
        cache = get_lead_cache()
        eligibility = await cache.load_eligibility(tenant_id, lead_id)
        if eligibility is not None and eligibility.is_eligible(cache.max_lead_age_days):
            await cache.set_section(
                tenant_id,
                lead_id,
                LeadCacheSection.DOCUMENTS,
                payload.model_dump(mode="json"),
            )

    async def _invalidate_documents(self, tenant_id: str, lead_id: UUID) -> None:
        await get_lead_cache().invalidate_sections(
            tenant_id,
            lead_id,
            LeadCacheSection.DOCUMENTS,
            LeadCacheSection.SUMMARY,
        )

    async def list_documents(
        self,
        tenant_id: str,
        *,
        lead_id: UUID,
        document_type: Optional[ClientDocumentType] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> ListClientDocumentsResponse:
        """List documents for a lead."""
        cache = get_lead_cache()
        if page == 1 and document_type is None:
            cached = await cache.get_section(tenant_id, lead_id, LeadCacheSection.DOCUMENTS)
            if cached is not None:
                payload = ListClientDocumentsResponse.model_validate(cached)
                if payload.page_size == page_size:
                    return payload

        offset = (page - 1) * page_size
        where = ["tenant_id = %s", "lead_id = %s"]
        params: list = [tenant_id, lead_id]

        if document_type is not None:
            where.append("document_type = %s")
            params.append(document_type.value)

        where_sql = " AND ".join(where)

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await self._validate_lead(cur, tenant_id, lead_id)

                    await cur.execute(
                        f"""
                        SELECT COUNT(*) AS total
                        FROM client_documents
                        WHERE {where_sql}
                        """,
                        tuple(params),
                    )
                    count_row = await cur.fetchone()
                    total = int(count_row["total"]) if count_row else 0

                    await cur.execute(
                        f"""
                        SELECT id, tenant_id, lead_id, title, filename, storage_key,
                               mime_type, size_bytes, document_type,
                               uploaded_by, created_at, updated_at
                        FROM client_documents
                        WHERE {where_sql}
                        ORDER BY created_at DESC
                        LIMIT %s OFFSET %s
                        """,
                        tuple(params + [page_size, offset]),
                    )
                    rows = await cur.fetchall()
                    payload = ListClientDocumentsResponse(
                        documents=[self._row_to_response(row) for row in rows],
                        total=total,
                        page=page,
                        page_size=page_size,
                    )
            if page == 1 and document_type is None:
                await self._cache_documents_if_eligible(tenant_id, lead_id, payload)
            return payload
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Error listing client documents: %s", exc, exc_info=True)
            raise DatabaseException(f"Failed to list client documents: {exc}") from exc

    async def get_document(
        self,
        tenant_id: str,
        document_id: str,
    ) -> Optional[ClientDocumentResponse]:
        """Fetch one document by id."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT id, tenant_id, lead_id, title, filename, storage_key,
                               mime_type, size_bytes, document_type,
                               uploaded_by, created_at, updated_at
                        FROM client_documents
                        WHERE tenant_id = %s AND id = %s
                        LIMIT 1
                        """,
                        (tenant_id, document_id),
                    )
                    row = await cur.fetchone()
                    if not row:
                        return None
                    return self._row_to_response(row)
        except Exception as exc:
            logger.error(
                "Error fetching client document %s: %s",
                document_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException(f"Failed to fetch client document: {exc}") from exc

    async def update_document_title(
        self,
        tenant_id: str,
        document_id: str,
        *,
        title: Optional[str],
    ) -> ClientDocumentResponse:
        """Update the display title for a client document."""
        clean_title = title.strip() if title and title.strip() else None
        now = datetime.now(timezone.utc)

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        UPDATE client_documents
                        SET title = %s, updated_at = %s
                        WHERE tenant_id = %s AND id = %s
                        RETURNING id, tenant_id, lead_id, title, filename, storage_key,
                                  mime_type, size_bytes, document_type,
                                  uploaded_by, created_at, updated_at
                        """,
                        (clean_title, now, tenant_id, document_id),
                    )
                    row = await cur.fetchone()
                    if not row:
                        raise BusinessLogicException(
                            f"Document {document_id} not found",
                            error_code=ErrorCode.RESOURCE_NOT_FOUND,
                        )
                    await conn.commit()
                    updated = self._row_to_response(row)
            await self._invalidate_documents(tenant_id, updated.lead_id)
            return updated
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error(
                "Error updating client document title %s: %s",
                document_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException(
                f"Failed to update client document title: {exc}"
            ) from exc

    async def get_view_url(
        self,
        tenant_id: str,
        document_id: str,
        *,
        expires_seconds: Optional[int] = None,
    ) -> DocumentViewUrlResponse:
        """Return a signed URL for viewing a stored document."""
        document = await self.get_document(tenant_id, document_id)
        if document is None:
            raise BusinessLogicException(
                f"Document {document_id} not found",
                error_code=ErrorCode.RESOURCE_NOT_FOUND,
            )

        self._assert_storage_key_belongs_to_tenant(
            tenant_id,
            document.storage_key,
            lead_id=document.lead_id,
            document_id=document.id,
        )

        signed_url, expiry = await self._storage.create_signed_view_url(
            document.storage_key,
            expires_seconds=expires_seconds,
        )
        return DocumentViewUrlResponse(
            url=signed_url,
            expires_in_seconds=expiry,
            mime_type=document.mime_type,
            filename=document.filename,
        )

    async def delete_document(self, tenant_id: str, document_id: str) -> UUID:
        """Delete document metadata and storage object."""
        document = await self.get_document(tenant_id, document_id)
        if document is None:
            raise BusinessLogicException(
                f"Document {document_id} not found",
                error_code=ErrorCode.RESOURCE_NOT_FOUND,
            )

        self._assert_storage_key_belongs_to_tenant(
            tenant_id,
            document.storage_key,
            lead_id=document.lead_id,
            document_id=document.id,
        )

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        DELETE FROM client_documents
                        WHERE tenant_id = %s AND id = %s
                        RETURNING id
                        """,
                        (tenant_id, document_id),
                    )
                    row = await cur.fetchone()
                    if not row:
                        raise BusinessLogicException(
                            f"Document {document_id} not found",
                            error_code=ErrorCode.RESOURCE_NOT_FOUND,
                        )
                    await conn.commit()
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error(
                "Error deleting client document %s: %s",
                document_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException(f"Failed to delete client document: {exc}") from exc

        await self._storage.delete_object(document.storage_key)
        await self._invalidate_documents(tenant_id, document.lead_id)
        return document.id


_documents_service: Optional[DocumentsService] = None


def get_documents_service() -> DocumentsService:
    """Return documents service singleton."""
    global _documents_service
    if _documents_service is None:
        _documents_service = DocumentsService()
    return _documents_service

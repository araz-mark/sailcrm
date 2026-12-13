"""Supabase Storage adapter for tenant-scoped client documents."""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import re
import uuid
from pathlib import Path
from typing import Optional, Tuple

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import BusinessLogicException, ErrorCode

logger = logging.getLogger(__name__)

_ALLOWED_EXTENSIONS = frozenset(
    {
        "jpg",
        "jpeg",
        "png",
        "gif",
        "webp",
        "pdf",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "csv",
    }
)
_MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB (Supabase free tier friendly)
_STORAGE_KEY_RE = re.compile(
    r"^uploads/documents/(?P<tenant_id>[^/]+)/(?P<lead_id>[^/]+)/(?P<document_id>[^/]+)/.+$"
)


def build_storage_key(
    tenant_id: str,
    lead_id: str,
    document_id: str,
    filename: str,
) -> str:
    """Build a tenant-scoped object key for Supabase Storage."""
    safe_name = Path(filename).name.replace(" ", "_")
    return f"uploads/documents/{tenant_id}/{lead_id}/{document_id}/{safe_name}"


def parse_storage_key(storage_key: str) -> Optional[dict[str, str]]:
    """Parse and validate a stored object key."""
    match = _STORAGE_KEY_RE.match(storage_key.strip())
    if not match:
        return None
    return match.groupdict()


class SupabaseStorageAdapter:
    """Upload, sign, and delete objects in Supabase Storage."""

    def __init__(self) -> None:
        config = get_config()
        self._storage_config = config.supabase_storage
        self._db_config = config.database
        self._bucket = self._storage_config.storage_bucket
        self._default_expiry = self._storage_config.signed_url_expiry_seconds

    def _storage_api_key(self) -> Optional[str]:
        """Return elevated Supabase API key for Storage.

        Prefer legacy ``DB_SERVICE_KEY`` (service_role JWT) because supabase-py 2.3
        handles JWT keys reliably; ``sb_secret_...`` keys may return Invalid API key.
        """
        legacy = (self._db_config.service_key or "").strip()
        if legacy:
            return legacy
        return self._db_config.effective_supabase_secret_key

    def _require_client(self):
        """Create a Supabase client using the elevated storage API key."""
        from supabase import create_client

        url = (self._storage_config.url or "").strip()
        api_key = self._storage_api_key()
        if not url:
            raise BusinessLogicException(
                "SUPABASE_URL is not configured",
                error_code=ErrorCode.CONFIGURATION_ERROR,
            )
        if not api_key:
            raise BusinessLogicException(
                "Set DB_SERVICE_KEY (service_role JWT) or SUPABASE_SECRET_KEY for Storage",
                error_code=ErrorCode.CONFIGURATION_ERROR,
            )
        return create_client(url, api_key)

    def validate_upload(
        self,
        filename: str,
        content_type: Optional[str],
        size_bytes: int,
    ) -> Tuple[str, str]:
        """Validate filename, size, and MIME type before upload."""
        if not filename or not filename.strip():
            raise BusinessLogicException(
                "Filename is required",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        if size_bytes <= 0:
            raise BusinessLogicException(
                "File is empty",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        if size_bytes > _MAX_FILE_SIZE_BYTES:
            raise BusinessLogicException(
                "File exceeds maximum allowed size of 10MB",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        ext = Path(filename).suffix.lower().lstrip(".")
        if ext not in _ALLOWED_EXTENSIONS:
            allowed = ", ".join(sorted(_ALLOWED_EXTENSIONS))
            raise BusinessLogicException(
                f"File extension '{ext}' is not allowed. Allowed: {allowed}",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        mime_type = (content_type or "").strip() or mimetypes.guess_type(filename)[0]
        if not mime_type:
            mime_type = "application/octet-stream"
        return ext, mime_type

    def generate_unique_filename(self, original_filename: str) -> str:
        """Return a collision-resistant filename preserving the extension."""
        ext = Path(original_filename).suffix.lower()
        unique_id = str(uuid.uuid4())[:8]
        return f"{unique_id}{ext}"

    async def upload_bytes(
        self,
        *,
        storage_key: str,
        content: bytes,
        content_type: str,
    ) -> str:
        """Upload bytes to Supabase Storage and return the storage key."""
        def _upload() -> str:
            client = self._require_client()
            bucket = client.storage.from_(self._bucket)
            bucket.upload(
                path=storage_key,
                file=content,
                file_options={
                    "content-type": content_type,
                    "cache-control": "3600",
                    "upsert": "false",
                },
            )
            return storage_key

        try:
            return await asyncio.to_thread(_upload)
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Supabase upload failed for %s: %s", storage_key, exc, exc_info=True)
            raise BusinessLogicException(
                "Failed to upload document to storage",
                error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
            ) from exc

    async def create_signed_view_url(
        self,
        storage_key: str,
        *,
        expires_seconds: Optional[int] = None,
    ) -> Tuple[str, int]:
        """Return a short-lived signed GET URL for a stored object."""
        expiry = expires_seconds or self._default_expiry

        def _sign() -> Tuple[str, int]:
            client = self._require_client()
            bucket = client.storage.from_(self._bucket)
            response = bucket.create_signed_url(storage_key, expiry)
            signed_url = response.get("signedURL") or response.get("signedUrl")
            if not signed_url:
                raise RuntimeError(f"Unexpected signed URL response: {response}")
            return signed_url, expiry

        try:
            return await asyncio.to_thread(_sign)
        except Exception as exc:
            logger.error(
                "Supabase signed URL failed for %s: %s",
                storage_key,
                exc,
                exc_info=True,
            )
            raise BusinessLogicException(
                "Failed to create document view URL",
                error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
            ) from exc

    async def delete_object(self, storage_key: str) -> None:
        """Delete an object from Supabase Storage."""
        def _delete() -> None:
            client = self._require_client()
            bucket = client.storage.from_(self._bucket)
            bucket.remove([storage_key])

        try:
            await asyncio.to_thread(_delete)
        except Exception as exc:
            logger.error(
                "Supabase delete failed for %s: %s",
                storage_key,
                exc,
                exc_info=True,
            )
            raise BusinessLogicException(
                "Failed to delete document from storage",
                error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
            ) from exc


_adapter: Optional[SupabaseStorageAdapter] = None


def get_supabase_storage_adapter() -> SupabaseStorageAdapter:
    """Return Supabase storage adapter singleton."""
    global _adapter
    if _adapter is None:
        _adapter = SupabaseStorageAdapter()
    return _adapter

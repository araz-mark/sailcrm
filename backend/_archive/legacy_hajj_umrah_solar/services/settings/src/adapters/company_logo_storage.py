"""Supabase Storage (or local media) adapter for tenant company logos."""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import BusinessLogicException, ErrorCode
from backend.libs.common.media_handler import get_media_handler
from backend.services.settings.src.domain.models import LogoUploadFile

logger = logging.getLogger(__name__)

_ALLOWED_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "gif", "webp"})
_MAX_LOGO_BYTES = 5 * 1024 * 1024  # 5 MB
_STORAGE_KEY_PREFIX = "uploads/tenants"
_STORAGE_KEY_RE = re.compile(r"^uploads/tenants/(?P<tenant_id>[^/]+)/logo/.+$")


@dataclass(frozen=True)
class StoredLogo:
    """Persisted object key plus the URL a browser can render."""

    storage_key: str
    display_url: str


def is_logo_storage_key(value: Optional[str]) -> bool:
    """Return True when ``value`` is an object key this adapter wrote (not an external URL)."""
    if not value or not isinstance(value, str):
        return False
    trimmed = value.strip()
    if trimmed.startswith(("http://", "https://")):
        return False
    return _STORAGE_KEY_RE.match(trimmed) is not None


def _storage_key_tenant(value: str) -> Optional[str]:
    match = _STORAGE_KEY_RE.match(value.strip())
    return match.group("tenant_id") if match else None


class CompanyLogoStorage:
    """Upload, sign and delete company logo objects behind one interface."""

    def __init__(self) -> None:
        config = get_config()
        self._storage_config = config.supabase_storage
        self._db_config = config.database
        self._storage_backend = (config.media.storage_backend or "local").lower()
        self._bucket = self._storage_config.storage_bucket
        self._signed_url_expiry = self._storage_config.signed_url_expiry_seconds

    async def upload_logo(self, *, tenant_id: str, upload: LogoUploadFile) -> StoredLogo:
        """Store a validated logo and return its key plus a browser-ready URL."""
        extension, content_type = self._validate(upload)
        unique_name = get_media_handler().generate_unique_filename(f"logo.{extension}")

        if self._storage_backend == "supabase":
            storage_key = f"{_STORAGE_KEY_PREFIX}/{tenant_id}/logo/{unique_name}"
            await self._upload_to_supabase(storage_key, upload.content, content_type)
            display_url, _ = await self.create_signed_url(storage_key)
            return StoredLogo(storage_key=storage_key, display_url=display_url)

        if self._storage_backend == "local":
            storage_key, display_url = await get_media_handler().save_file_content(
                content=upload.content,
                filename=unique_name,
                content_type=content_type,
                entity_type="tenants",
                tenant_id=tenant_id,
                entity_id="logo",
            )
            return StoredLogo(storage_key=storage_key, display_url=display_url)

        raise BusinessLogicException(
            f"Unsupported MEDIA_STORAGE_BACKEND: {self._storage_backend}",
            error_code=ErrorCode.CONFIGURATION_ERROR,
        )

    async def create_signed_url(
        self,
        storage_key: str,
        *,
        expires_seconds: Optional[int] = None,
    ) -> Tuple[str, int]:
        """Return a short-lived signed GET URL for a stored logo."""
        if self._storage_backend == "local":
            local_url = get_media_handler().get_file_url(
                entity_type="",
                tenant_id="",
                relative_path=storage_key,
            )
            return local_url, 0

        expiry = expires_seconds or self._signed_url_expiry

        def _sign() -> Tuple[str, int]:
            client = self._require_supabase_client()
            bucket = client.storage.from_(self._bucket)
            response = bucket.create_signed_url(storage_key, expiry)
            signed_url = response.get("signedURL") or response.get("signedUrl")
            if not signed_url:
                raise RuntimeError(f"Unexpected signed URL response for {storage_key}")
            return signed_url, expiry

        try:
            return await asyncio.to_thread(_sign)
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Signed URL failed for %s: %s", storage_key, exc, exc_info=True)
            raise BusinessLogicException(
                "Failed to create logo view URL",
                error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
            ) from exc

    async def resolve_display_url(
        self,
        logo_url: Optional[str],
        *,
        tenant_id: str,
    ) -> Optional[str]:
        """Map a stored ``logo_url`` value to a URL a browser can load."""
        if not logo_url or not str(logo_url).strip():
            return None

        raw = str(logo_url).strip()
        if raw.startswith(("http://", "https://")):
            return raw
        if not is_logo_storage_key(raw):
            return raw

        key_tenant = _storage_key_tenant(raw)
        if key_tenant and key_tenant != tenant_id:
            logger.warning(
                "Logo storage key tenant mismatch key_tenant=%s request_tenant=%s",
                key_tenant,
                tenant_id,
            )
            return None

        signed_url, _ = await self.create_signed_url(raw)
        return signed_url

    async def delete_logo(self, storage_key: str) -> None:
        """Remove a stored logo object (best effort)."""
        if not is_logo_storage_key(storage_key):
            return

        try:
            if self._storage_backend == "local":
                file_path = get_media_handler().media_root / Path(storage_key)
                file_path.unlink(missing_ok=True)
                return

            def _delete() -> None:
                client = self._require_supabase_client()
                client.storage.from_(self._bucket).remove([storage_key])

            await asyncio.to_thread(_delete)
        except Exception as exc:
            logger.warning("Failed to delete logo %s: %s", storage_key, exc)

    def _validate(self, upload: LogoUploadFile) -> Tuple[str, str]:
        """Return ``(extension, content_type)`` for an acceptable logo file."""
        filename = (upload.filename or "").strip()
        if not filename:
            raise BusinessLogicException(
                "Filename is required",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        if not upload.content:
            raise BusinessLogicException(
                "Logo file is empty",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        if len(upload.content) > _MAX_LOGO_BYTES:
            raise BusinessLogicException(
                "Logo exceeds the maximum allowed size of 5MB",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        extension = Path(filename).suffix.lower().lstrip(".")
        if extension not in _ALLOWED_EXTENSIONS:
            allowed = ", ".join(sorted(_ALLOWED_EXTENSIONS))
            raise BusinessLogicException(
                f"Logo must be an image ({allowed})",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        content_type = (upload.content_type or "").strip() or mimetypes.guess_type(filename)[0]
        if not content_type or not content_type.startswith("image/"):
            raise BusinessLogicException(
                "Logo must be an image file",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        return extension, content_type

    def _require_supabase_client(self):
        """Build a Supabase client for Storage (service role key, server only)."""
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

    def _storage_api_key(self) -> Optional[str]:
        legacy_key = (self._db_config.service_key or "").strip()
        if legacy_key:
            return legacy_key
        return self._db_config.effective_supabase_secret_key

    async def _upload_to_supabase(
        self,
        storage_key: str,
        content: bytes,
        content_type: str,
    ) -> None:
        def _upload() -> None:
            client = self._require_supabase_client()
            client.storage.from_(self._bucket).upload(
                path=storage_key,
                file=content,
                file_options={
                    "content-type": content_type,
                    "cache-control": "3600",
                    "upsert": "true",
                },
            )

        try:
            await asyncio.to_thread(_upload)
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Logo upload failed for %s: %s", storage_key, exc, exc_info=True)
            raise BusinessLogicException(
                "Failed to upload logo to storage",
                error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
            ) from exc


_logo_storage: Optional[CompanyLogoStorage] = None


def get_company_logo_storage() -> CompanyLogoStorage:
    """Return the process-wide company logo storage adapter."""
    global _logo_storage
    if _logo_storage is None:
        _logo_storage = CompanyLogoStorage()
    return _logo_storage

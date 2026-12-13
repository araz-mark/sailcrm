"""Supabase Storage (or local media) adapter for product images.

The form uploads one file before it saves the product, so there is no product id
to namespace the object under yet::

    uploads/products/{tenant_id}/{unique_name}

``product_images.url`` keeps the *object key* (or an external URL the tenant
pasted), never a signed URL — signed URLs expire after
``SUPABASE_STORAGE_SIGNED_URL_EXPIRY_SECONDS``. ``display_url`` signs a key when
a response is built, and ``stored_value`` maps a value that came back from the
client (a signed URL echoed by the edit drawer, for instance) onto the key to
persist.

Follows ``backend/services/settings/src/adapters/company_logo_storage.py``:
Supabase Storage first, local ``media/`` fallback for development, and every
third-party failure wrapped as ``BusinessLogicException`` with
``EXTERNAL_SERVICE_ERROR``. Services depend on this interface, never on the
Supabase client directly.
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import re
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import unquote

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import (
    BusinessLogicException,
    ErrorCode,
    ValidationException,
)
from backend.libs.common.media_handler import get_media_handler
from backend.services.products.src.domain.models import ImageUploadFile, StoredImage

logger = logging.getLogger(__name__)

# Mirrors `MAX_FILE_MB` in ProductImageUpload.tsx and the logo adapter's cap.
_ALLOWED_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "webp", "gif"})
_MAX_IMAGE_BYTES = 5 * 1024 * 1024
_STORAGE_KEY_PREFIX = "uploads/products"
_LOCAL_URL_PREFIX = "/media/"
_KEY_RE = re.compile(
    rf"^{_STORAGE_KEY_PREFIX}/(?P<tenant_id>[^/]+)/(?P<name>[^/]+)$"
)
# Signed, public and authenticated Supabase URLs all carry the object path.
_OBJECT_URL_RE = re.compile(
    r"/storage/v1/object/(?:sign|public|authenticated)"
    r"/(?P<bucket>[^/]+)/(?P<path>[^?#]+)"
)


class ProductImageStorage:
    """Upload, sign and delete catalogue images behind one interface."""

    def __init__(self) -> None:
        config = get_config()
        self._storage_backend = (config.media.storage_backend or "local").lower()
        self._bucket = config.supabase_storage.storage_bucket

    async def upload_image(
        self,
        *,
        tenant_id: str,
        upload: ImageUploadFile,
    ) -> StoredImage:
        """Store a validated image and return its key plus a browser-ready URL."""
        extension, content_type = self._validate(upload)
        handler = get_media_handler()
        filename = handler.generate_unique_filename(f"image.{extension}")

        try:
            storage_key, _discarded_url = await handler.save_file_content(
                content=upload.content,
                filename=filename,
                content_type=content_type,
                entity_type="products",
                tenant_id=tenant_id,
            )
        except Exception as exc:  # noqa: BLE001 - normalised for the API
            logger.error(
                "Product image upload failed for tenant %s", tenant_id, exc_info=True
            )
            raise BusinessLogicException(
                "Failed to upload the product image",
                error_code=ErrorCode.EXTERNAL_SERVICE_ERROR,
            ) from exc

        # `save_file_content` also returns WhatsApp's proxy URL for the Supabase
        # backend, which is not this service's route — sign from the key instead.
        storage_key = storage_key.replace("\\", "/")
        return StoredImage(
            storage_key=storage_key,
            display_url=await self.display_url(storage_key, tenant_id=tenant_id) or "",
        )

    async def display_url(
        self,
        value: Optional[str],
        *,
        tenant_id: str,
    ) -> Optional[str]:
        """Map a stored value to a URL the browser can load."""
        if not value or not str(value).strip():
            return None

        raw = str(value).strip()
        if raw.startswith(("http://", "https://")):
            return raw

        match = _KEY_RE.match(raw)
        if match is None:
            return raw
        if match.group("tenant_id") != tenant_id:
            logger.warning(
                "Product image key tenant mismatch key_tenant=%s request_tenant=%s",
                match.group("tenant_id"),
                tenant_id,
            )
            return None

        try:
            return get_media_handler().get_download_url(raw)
        except Exception as exc:  # noqa: BLE001 - a broken image must not fail the page
            logger.warning("Could not sign product image %s: %s", raw, exc)
            return None

    def stored_value(
        self,
        value: Optional[str],
        *,
        tenant_id: str,
        field: str = "image_url",
    ) -> Optional[str]:
        """Normalise a form value into what ``product_images.url`` keeps.

        Accepts an object key this adapter wrote, a `/media/...` or Supabase URL
        pointing at one of our objects, or any absolute URL the tenant pasted.
        ``field`` only names the input in the error body; the shop gallery
        passes ``images`` so the drawer can highlight the right control.
        """
        if value is None:
            return None

        raw = value.strip()
        if not raw:
            return None

        key = self._key_from_url(raw)
        if key is None:
            if raw.startswith(("http://", "https://")):
                return raw
            if _KEY_RE.match(raw) is None:
                raise ValidationException(
                    "image_url must be an uploaded image or an absolute URL",
                    field=field,
                )
            key = raw

        match = _KEY_RE.match(key)
        if match is None or match.group("tenant_id") != tenant_id:
            raise ValidationException(
                "image_url does not belong to this tenant",
                field=field,
            )
        return key

    async def delete_image(self, value: Optional[str]) -> None:
        """Remove a replaced object (best effort, never fails the request)."""
        if not value:
            return

        key = value.strip()
        if _KEY_RE.match(key) is None:
            return

        try:
            if self._storage_backend == "local":
                (get_media_handler().media_root / Path(key)).unlink(missing_ok=True)
                return
            if self._storage_backend != "supabase":
                # GCS/S3 buckets keep the object; an orphan is cheaper than a
                # delete call this adapter cannot make.
                logger.info("Leaving %s in place on the %s backend", key, self._storage_backend)
                return
            await asyncio.to_thread(self._remove_object, key)
        except Exception as exc:  # noqa: BLE001 - orphaned objects are not fatal
            logger.warning("Failed to delete product image %s: %s", key, exc)

    def _validate(self, upload: ImageUploadFile) -> Tuple[str, str]:
        """Return ``(extension, content_type)`` for an acceptable image."""
        filename = (upload.filename or "").strip()
        if not filename:
            raise ValidationException("A file name is required", field="file")
        if not upload.content:
            raise ValidationException("The image file is empty", field="file")
        if len(upload.content) > _MAX_IMAGE_BYTES:
            raise ValidationException("The image must be 5 MB or smaller", field="file")

        extension = Path(filename).suffix.lower().lstrip(".")
        if extension not in _ALLOWED_EXTENSIONS:
            allowed = ", ".join(sorted(_ALLOWED_EXTENSIONS))
            raise ValidationException(
                f"The image must be one of: {allowed}",
                field="file",
            )

        content_type = (upload.content_type or "").strip()
        content_type = content_type or mimetypes.guess_type(filename)[0]
        if not content_type or not content_type.startswith("image/"):
            raise ValidationException("The file must be an image", field="file")

        return extension, content_type

    def _key_from_url(self, raw: str) -> Optional[str]:
        """Extract our object key from a `/media/` or Supabase URL, if it is one."""
        if raw.startswith(_LOCAL_URL_PREFIX):
            return unquote(raw[len(_LOCAL_URL_PREFIX):]).lstrip("/")

        match = _OBJECT_URL_RE.search(raw)
        if match is None or match.group("bucket") != self._bucket:
            return None
        return unquote(match.group("path"))

    def _remove_object(self, storage_key: str) -> None:
        """Delete one object from Supabase Storage (blocking client)."""
        client = self._supabase_client()
        client.storage.from_(self._bucket).remove([storage_key])

    def _supabase_client(self):
        """Build a Supabase client for Storage (service role key, server only)."""
        from supabase import create_client

        config = get_config()
        url = (config.supabase_storage.url or "").strip()
        api_key = (config.database.service_key or "").strip() or (
            config.database.effective_supabase_secret_key or ""
        )
        if not url:
            raise BusinessLogicException(
                "SUPABASE_URL is not configured",
                error_code=ErrorCode.CONFIGURATION_ERROR,
            )
        if not api_key:
            raise BusinessLogicException(
                "Set DB_SERVICE_KEY or SUPABASE_SECRET_KEY for Storage",
                error_code=ErrorCode.CONFIGURATION_ERROR,
            )
        return create_client(url, api_key)


_product_image_storage: Optional[ProductImageStorage] = None


def get_product_image_storage() -> ProductImageStorage:
    """Return the process-wide product image storage adapter."""
    global _product_image_storage
    if _product_image_storage is None:
        _product_image_storage = ProductImageStorage()
    return _product_image_storage

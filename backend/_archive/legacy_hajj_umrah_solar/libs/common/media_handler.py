"""
Media File Handler Utility
Shared utility for handling file uploads, storage, and retrieval.
Supports local, GCP Cloud Storage, and Supabase Storage backends.
"""

import asyncio
import io
import os
import uuid
import logging
import mimetypes
from pathlib import Path
from typing import Optional, Tuple, BinaryIO
from datetime import datetime
from fastapi import UploadFile, HTTPException
from backend.libs.common.config import get_config

logger = logging.getLogger(__name__)


class MediaHandler:
    """Media file handler for uploads and storage operations."""
    
    def __init__(self):
        """Initialize media handler with configuration."""
        self.config = get_config().media
        # Check if media_url is configured, otherwise fallback to default
        if self.config.media_url:
            self.media_url = self.config.media_url.rstrip('/')
        else:
            self.media_url = "/media"
            
        self.allowed_extensions = self.config.get_allowed_extensions_list()
        self.max_file_size = self.config.get_max_file_size_bytes()
        self.storage_backend = self.config.storage_backend.lower()
        
        # Resolve media_root to absolute path
        # If relative path, resolve from project root
        media_root_path = Path(self.config.media_root)
        if not media_root_path.is_absolute():
            # Get project root (3 levels up from backend/libs/common/)
            project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../'))
            media_root_path = Path(project_root) / media_root_path
        self.media_root = media_root_path.resolve()
        
        # Ensure media root exists for local storage
        if self.storage_backend == "local":
            self.media_root.mkdir(parents=True, exist_ok=True)
            logger.info(f"Media root initialized: {self.media_root}")
    
    def validate_file(self, file: UploadFile) -> Tuple[bool, Optional[str]]:
        """
        Validate uploaded file.
        
        Args:
            file: FastAPI UploadFile object
            
        Returns:
            Tuple of (is_valid, error_message)
        """
        # Check file size
        if hasattr(file, 'size') and file.size and file.size > self.max_file_size:
            max_size_mb = self.max_file_size / (1024 * 1024)
            return False, f"File size exceeds maximum allowed size of {max_size_mb}MB"
        
        # Check file extension
        if not file.filename:
            return False, "Filename is required"
        
        file_ext = Path(file.filename).suffix.lower().lstrip('.')
        if file_ext not in self.allowed_extensions:
            return False, f"File extension '{file_ext}' is not allowed. Allowed extensions: {', '.join(self.allowed_extensions)}"
        
        # Check MIME type
        mime_type, _ = mimetypes.guess_type(file.filename)
        if mime_type:
            # Validate MIME type matches extension
            expected_mime_types = {
                'jpg': ['image/jpeg'],
                'jpeg': ['image/jpeg'],
                'png': ['image/png'],
                'gif': ['image/gif'],
                'webp': ['image/webp'],
            }
            if file_ext in expected_mime_types:
                if mime_type not in expected_mime_types[file_ext]:
                    return False, f"MIME type '{mime_type}' does not match file extension"
        
        return True, None
    
    def generate_unique_filename(self, original_filename: str, prefix: Optional[str] = None) -> str:
        """
        Generate a unique filename to prevent conflicts.
        
        Args:
            original_filename: Original filename
            prefix: Optional prefix for the filename
            
        Returns:
            Unique filename string
        """
        file_ext = Path(original_filename).suffix.lower()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        unique_id = str(uuid.uuid4())[:8]
        
        if prefix:
            filename = f"{prefix}_{timestamp}_{unique_id}{file_ext}"
        else:
            filename = f"{timestamp}_{unique_id}{file_ext}"
        
        return filename
    
    def _load_gcp_credentials(self):
        """
        Load GCP credentials from JSON string or file.
        Handles:
        1. Plain JSON string (standard)
        2. Base64 encoded JSON string (to avoid deploy truncation/escaping issues)
        3. Single-quoted Python dict string (legacy/fallback)
        """
        from google.oauth2 import service_account
        import json
        import base64
        import binascii
        
        if self.config.gcp_credentials_json:
            creds_str = self.config.gcp_credentials_json.strip()
            
            # Debug logging
            cred_len = len(creds_str)
            preview = creds_str[:20] if cred_len > 20 else "SHORT"
            logger.info(f"Parsing GCP credentials. Len: {cred_len}, Start: {preview}")

            credentials_info = None

            # 1. Try Base64 Decode first (if it doesn't look like JSON/Dict)
            if not creds_str.startswith('{'):
                try:
                    decoded = base64.b64decode(creds_str).decode('utf-8')
                    logger.info("Successfully decoded Base64 credentials")
                    credentials_info = json.loads(decoded)
                except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError):
                    # Not valid base64 or not valid JSON after decode
                    pass

            # 2. Try Standard JSON
            if credentials_info is None:
                try:
                    credentials_info = json.loads(creds_str)
                except json.JSONDecodeError:
                    pass
            
            # 3. Try Literal Eval (Single quoted)
            if credentials_info is None:
                try:
                    import ast
                    logger.warning("Attempting literal eval for credentials")
                    credentials_info = ast.literal_eval(creds_str)
                except (ValueError, SyntaxError) as e:
                    pass

            if credentials_info:
                return service_account.Credentials.from_service_account_info(credentials_info)
            
            # If we reached here, all parsing failed
            logger.error(f"Failed to parse GCP credentials. Content (masked): {creds_str[:10]}...{creds_str[-10:]}")
            raise ValueError("Could not parse GCP credentials (tried Base64, JSON, and Literal)")
            
        elif self.config.gcp_credentials_path:
            return service_account.Credentials.from_service_account_file(
                self.config.gcp_credentials_path
            )
            
        return None

    def get_file_path(
        self,
        entity_type: str,
        tenant_id: str,
        entity_id: Optional[str] = None,
        filename: Optional[str] = None
    ) -> Path:
        """
        Generate file path based on entity type, tenant, and entity ID.
        
        Args:
            entity_type: Type of entity (packages, hotels, vendors, users)
            tenant_id: Tenant ID for multi-tenant isolation
            entity_id: Optional entity ID for entity-specific folders
            filename: Optional filename
            
        Returns:
            Path object for the file
        """
        # Build path: uploads/{entity_type}/{tenant_id}/{entity_id}/filename
        path_parts = ["uploads", entity_type, tenant_id]
        
        if entity_id:
            path_parts.append(entity_id)
        
        if filename:
            path_parts.append(filename)
        
        return self.media_root / Path(*path_parts)
    
    def get_file_url(
        self,
        entity_type: str,
        tenant_id: str,
        entity_id: Optional[str] = None,
        filename: Optional[str] = None,
        relative_path: Optional[str] = None
    ) -> str:
        """
        Generate file URL for accessing the file.
        
        Args:
            entity_type: Type of entity (packages, hotels, vendors, users)
            tenant_id: Tenant ID for multi-tenant isolation
            entity_id: Optional entity ID for entity-specific folders
            filename: Optional filename
            relative_path: Optional relative path (if file is already stored)
            
        Returns:
            URL string for accessing the file
        """
        if relative_path:
            # If relative_path is provided, use it directly
            return f"{self.media_url}/{relative_path.lstrip('/')}"
        
        # Build URL from components
        url_parts = ["uploads", entity_type, tenant_id]
        
        if entity_id:
            url_parts.append(entity_id)
        
        if filename:
            url_parts.append(filename)
        
        return f"{self.media_url}/{'/'.join(url_parts)}"
    
    async def save_file_content(
        self,
        content: bytes,
        filename: str,
        content_type: str,
        entity_type: str,
        tenant_id: str,
        entity_id: Optional[str] = None
    ) -> Tuple[str, str]:
        """
        Save raw file content to storage.
        
        Args:
            content: Raw file content bytes
            filename: Target filename
            content_type: MIME type of the content
            entity_type: Type of entity (packages, hotels, vendors, users)
            tenant_id: Tenant ID for multi-tenant isolation
            entity_id: Optional entity ID for entity-specific folders
            
        Returns:
            Tuple of (relative_path, full_url)
            
        Raises:
            HTTPException: If save operation fails
        """
        relative_path = f"uploads/{entity_type}/{tenant_id}"
        if entity_id:
            relative_path += f"/{entity_id}"
        relative_path += f"/{filename}"

        try:
            if self.storage_backend == "local":
                file_path = self.get_file_path(entity_type, tenant_id, entity_id, filename)
                file_path.parent.mkdir(parents=True, exist_ok=True)
                await self._save_to_local(content, file_path)
                relative_path = str(file_path.relative_to(self.media_root)).replace("\\", "/")
                url = self.get_file_url(entity_type, tenant_id, entity_id, filename)
                logger.info("File saved successfully (local): %s", relative_path)
                return relative_path, url

            if self.storage_backend == "gcp":
                await self._save_to_gcp(
                    content, content_type, entity_type, tenant_id, entity_id, filename
                )
                url = await self._get_gcp_url(relative_path)
                return relative_path, url

            if self.storage_backend == "supabase":
                await self._save_to_supabase(content, content_type, relative_path)
                # Proxy URL path used by WhatsApp / media routes (not a signed URL).
                url = f"/api/v1/whatsapp/media/{relative_path}"
                logger.info("File saved successfully (supabase): %s", relative_path)
                return relative_path, url

            raise HTTPException(
                status_code=500,
                detail=f"Unsupported storage backend: {self.storage_backend}",
            )

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error saving file: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to save file: {str(e)}")

    async def save_uploaded_file(
        self,
        file: UploadFile,
        entity_type: str,
        tenant_id: str,
        entity_id: Optional[str] = None,
        custom_filename: Optional[str] = None
    ) -> Tuple[str, str]:
        """
        Save uploaded file to storage.
        
        Args:
            file: FastAPI UploadFile object
            entity_type: Type of entity (packages, hotels, vendors, users)
            tenant_id: Tenant ID for multi-tenant isolation
            entity_id: Optional entity ID for entity-specific folders
            custom_filename: Optional custom filename (if not provided, generates unique name)
            
        Returns:
            Tuple of (relative_path, full_url)
            
        Raises:
            HTTPException: If file validation fails or save operation fails
        """
        # Validate file
        is_valid, error_message = self.validate_file(file)
        if not is_valid:
            raise HTTPException(status_code=400, detail=error_message)
        
        # Generate filename
        if custom_filename:
            filename = custom_filename
        else:
            original_filename = file.filename or "upload"
            filename = self.generate_unique_filename(original_filename)
        
        # Read file content
        content = await file.read()
        content_type = file.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
        
        # Use common save method
        return await self.save_file_content(
            content=content,
            filename=filename,
            content_type=content_type,
            entity_type=entity_type,
            tenant_id=tenant_id,
            entity_id=entity_id
        )
    
    async def _save_to_local(self, content: bytes, file_path: Path) -> None:
        """Save bytes to local filesystem."""
        try:
            # Ensure parent directory exists
            file_path.parent.mkdir(parents=True, exist_ok=True)
            logger.debug(f"Ensuring directory exists: {file_path.parent}")
            
            # Write to file
            with open(file_path, "wb") as f:
                f.write(content)
            
            # Verify file was written
            if file_path.exists():
                file_size = file_path.stat().st_size
                logger.info(f"File saved successfully to local storage: {file_path} ({file_size} bytes)")
            else:
                raise Exception(f"File was not created at expected path: {file_path}")
            
        except Exception as e:
            logger.error(f"Error saving to local storage: {e}", exc_info=True)
            logger.error(f"Attempted to save to: {file_path.absolute()}")
            raise
    
    async def _save_to_gcp(
        self, 
        content: bytes, 
        content_type: str,
        entity_type: str, 
        tenant_id: str, 
        entity_id: Optional[str], 
        filename: str
    ) -> None:
        """Save bytes to GCP Cloud Storage."""
        try:
            # Import GCP storage client
            from google.cloud import storage
            
            # Initialize GCP client
            credentials = self._load_gcp_credentials()
            
            client = storage.Client(
                project=self.config.gcp_project_id,
                credentials=credentials
            )
            
            bucket = client.bucket(self.config.gcp_bucket_name)
            
            # Build blob path
            blob_path = f"uploads/{entity_type}/{tenant_id}"
            if entity_id:
                blob_path += f"/{entity_id}"
            blob_path += f"/{filename}"
            
            # Create blob and upload
            blob = bucket.blob(blob_path)
            blob.content_type = content_type
            
            # Upload content
            blob.upload_from_string(content, content_type=blob.content_type)
            
            logger.debug(f"File saved to GCP: {blob_path}")
            
        except ImportError:
            raise HTTPException(
                status_code=500,
                detail="GCP Cloud Storage client not installed. Install with: pip install google-cloud-storage"
            )
        except Exception as e:
            logger.error(f"Error saving to GCP: {e}")
            raise
    
    def get_file_stream(self, relative_path: str) -> Tuple[BinaryIO, str, int]:
        """
        Get a file stream for a given path.
        Used for proxying downloads to bypass CORS or keep URLs private.
        
        Args:
            relative_path: Path to file in storage
            
        Returns:
            Tuple of (file_stream, content_type, file_size)
        """
        try:
            normalized_path = relative_path.replace("\\", "/").lstrip("/")
            if self.storage_backend == "local":
                file_path = self.media_root / normalized_path
                
                if not file_path.exists():
                    raise FileNotFoundError(f"File not found: {file_path}")
                    
                content_type, _ = mimetypes.guess_type(file_path.name)
                file_size = file_path.stat().st_size
                
                return open(file_path, "rb"), content_type or "application/octet-stream", file_size
                
            if self.storage_backend == "gcp":
                from google.cloud import storage
                
                credentials = self._load_gcp_credentials()
                client = storage.Client(
                    project=self.config.gcp_project_id,
                    credentials=credentials
                )
                bucket = client.bucket(self.config.gcp_bucket_name)
                blob = bucket.blob(normalized_path)
                
                if not blob.exists():
                     raise FileNotFoundError(f"File not found in GCP: {normalized_path}")
                
                # Fetch metadata
                blob.reload()
                content_type = blob.content_type or "application/octet-stream"
                file_size = blob.size
                
                return blob.open("rb"), content_type, file_size

            if self.storage_backend == "supabase":
                return self._get_supabase_file_stream(normalized_path)
                
            raise FileNotFoundError(
                f"Unsupported storage backend for stream: {self.storage_backend}"
            )
                
        except Exception as e:
            logger.error(f"Error getting file stream: {e}")
            raise

    def _supabase_client(self):
        """Create elevated Supabase client for Storage (service role / secret)."""
        from supabase import create_client

        cfg = get_config()
        url = (cfg.supabase_storage.url or "").strip()
        legacy = (cfg.database.service_key or "").strip()
        api_key = legacy or (cfg.database.effective_supabase_secret_key or "")
        if not url or not api_key:
            raise HTTPException(
                status_code=500,
                detail="Supabase Storage is not configured (SUPABASE_URL / DB_SERVICE_KEY)",
            )
        return create_client(url, api_key)

    async def _save_to_supabase(
        self,
        content: bytes,
        content_type: str,
        storage_key: str,
    ) -> None:
        """Upload bytes to the configured Supabase Storage bucket."""

        def _upload() -> None:
            client = self._supabase_client()
            bucket_name = get_config().supabase_storage.storage_bucket
            bucket = client.storage.from_(bucket_name)
            bucket.upload(
                path=storage_key,
                file=content,
                file_options={
                    "content-type": content_type or "application/octet-stream",
                    "cache-control": "3600",
                    "upsert": "true",
                },
            )

        try:
            await asyncio.to_thread(_upload)
        except HTTPException:
            raise
        except Exception as exc:
            logger.error("Supabase media upload failed for %s: %s", storage_key, exc, exc_info=True)
            detail = "Failed to upload media to Supabase Storage"
            # The bucket keeps its own MIME whitelist; name the gap so the caller
            # (and the UI toast) says what to fix instead of a generic 500.
            if "invalid_mime_type" in str(exc):
                detail = (
                    f"The media bucket does not allow '{content_type}'. "
                    "Add it to the bucket's allowed MIME types "
                    "(backend/scripts/ensure_supabase_bucket_mime_types.py --apply)."
                )
            raise HTTPException(
                status_code=500,
                detail=detail,
            ) from exc

    def _get_supabase_file_stream(self, storage_key: str) -> Tuple[BinaryIO, str, int]:
        """Download an object from Supabase Storage into a memory stream."""
        client = self._supabase_client()
        bucket_name = get_config().supabase_storage.storage_bucket
        bucket = client.storage.from_(bucket_name)
        data = bucket.download(storage_key)
        if data is None:
            raise FileNotFoundError(f"File not found in Supabase: {storage_key}")
        content = data if isinstance(data, (bytes, bytearray)) else bytes(data)
        content_type, _ = mimetypes.guess_type(storage_key)
        stream = io.BytesIO(content)
        return stream, content_type or "application/octet-stream", len(content)

    def get_download_url(self, relative_path: str, expiry_seconds: int = 3600) -> str:
        """
        Get a download URL for a file.
        For GCP/Supabase: Returns a signed URL.
        For Local: Returns the relative media path.
        
        Args:
            relative_path: Path in storage
            expiry_seconds: Signed URL valid duration
            
        Returns:
            URL string
        """
        if self.storage_backend == "gcp":
            return self._get_gcp_signed_url(relative_path, expiry_seconds)
        if self.storage_backend == "supabase":
            signed = self._get_supabase_signed_url(relative_path, expiry_seconds)
            if signed:
                return signed
            raise HTTPException(
                status_code=500,
                detail="Failed to create Supabase signed URL for media",
            )
        return f"{self.media_url}/{relative_path.lstrip('/')}"

    def _get_supabase_signed_url(
        self, storage_key: str, expiry_seconds: int = 3600
    ) -> Optional[str]:
        """Create a temporary signed HTTPS URL for Gupshup/public fetchers."""
        try:
            client = self._supabase_client()
            bucket_name = get_config().supabase_storage.storage_bucket
            key = storage_key.lstrip("/")
            result = client.storage.from_(bucket_name).create_signed_url(
                key, expiry_seconds
            )
            if isinstance(result, dict):
                for field in ("signedURL", "signedUrl", "signed_url"):
                    value = result.get(field)
                    if isinstance(value, str) and value.strip():
                        url = value.strip()
                        if url.startswith("http"):
                            return url
                        base = (get_config().supabase_storage.url or "").rstrip("/")
                        return f"{base}{url}" if base else url
            if isinstance(result, str) and result.strip():
                return result.strip()
        except Exception as exc:
            logger.error(
                "Supabase signed URL failed for %s: %s", storage_key, exc, exc_info=True
            )
        return None

    def _get_gcp_signed_url(self, relative_path: str, expiry_seconds: int = 3600) -> str:
        """Generate a signed URL for a GCP blob."""
        try:
            from datetime import timedelta

            from google.auth.transport.requests import Request as GoogleAuthRequest
            from google.cloud import storage

            credentials = self._load_gcp_credentials()
            auth_request = GoogleAuthRequest()
            try:
                if not credentials.valid:
                    credentials.refresh(auth_request)
                elif not getattr(credentials, "token", None):
                    credentials.refresh(auth_request)
            except Exception:
                pass

            # Create a storage client with credentials
            client = storage.Client(
                project=self.config.gcp_project_id,
                credentials=credentials,
            )

            bucket = client.bucket(self.config.gcp_bucket_name)
            blob = bucket.blob(relative_path)

            sa = getattr(credentials, "service_account_email", None)
            if isinstance(sa, str) and sa.strip():
                sa = sa.strip()
            else:
                sa = (os.environ.get("GCS_SIGNING_SERVICE_ACCOUNT_EMAIL") or "").strip() or None
            token = getattr(credentials, "token", None)

            signing: dict = {
                "version": "v4",
                "expiration": timedelta(seconds=expiry_seconds),
                "method": "GET",
            }
            # Cloud Run / GCE: both are required or the client falls back to local signing (no private key).
            if sa and token:
                signing["service_account_email"] = sa
                signing["access_token"] = token

            url = blob.generate_signed_url(**signing)
            return url
            
        except ImportError:
            logger.error("GCP Cloud Storage client not installed")
            return f"https://storage.googleapis.com/{self.config.gcp_bucket_name}/{relative_path}"
        except Exception as e:
            logger.error(f"Error generating signed URL: {e}")
            return f"https://storage.googleapis.com/{self.config.gcp_bucket_name}/{relative_path}"

    async def _get_gcp_url(self, relative_path: str) -> str:
        """Get public URL for GCP Cloud Storage file."""
        # For backward compatibility, maybe change to use signed URL or keep public
        # Using public URL for saved_file_content return value
        try:
            from google.cloud import storage
            
            credentials = self._load_gcp_credentials()
            
            client = storage.Client(
                project=self.config.gcp_project_id,
                credentials=credentials
            )
            
            bucket = client.bucket(self.config.gcp_bucket_name)
            blob = bucket.blob(relative_path)
            
            return blob.public_url
            
        except Exception as e:
            logger.error(f"Error getting GCP URL: {e}")
            return f"https://storage.googleapis.com/{self.config.gcp_bucket_name}/{relative_path}"
    
    async def delete_file(self, relative_path: str) -> bool:
        """
        Delete file from storage.
        
        Args:
            relative_path: Relative path to the file (from media_root)
                          Can use forward slashes (URL format) or backslashes (Windows)
            
        Returns:
            True if file was deleted, False otherwise
        """
        try:
            if self.storage_backend == "local":
                # Normalize path separators (convert backslashes to forward slashes, then to Path)
                normalized_path = relative_path.replace('\\', '/')
                file_path = self.media_root / normalized_path
                if file_path.exists():
                    file_path.unlink()
                    logger.info(f"File deleted: {relative_path} -> {file_path}")
                    return True
                else:
                    logger.warning(f"File not found for deletion: {relative_path} (checked: {file_path})")
                    return False
                    
            elif self.storage_backend == "gcp":
                try:
                    from google.cloud import storage
                    
                    # Initialize GCP client
                    credentials = self._load_gcp_credentials()
                    
                    client = storage.Client(
                        project=self.config.gcp_project_id,
                        credentials=credentials
                    )
                    
                    bucket = client.bucket(self.config.gcp_bucket_name)
                    blob = bucket.blob(relative_path)
                    blob.delete()
                    
                    logger.info(f"File deleted from GCP: {relative_path}")
                    return True
                    
                except ImportError:
                    logger.error("GCP Cloud Storage client not installed")
                    return False
                except Exception as e:
                    logger.error(f"Error deleting from GCP: {e}")
                    return False
            else:
                logger.error(f"Unsupported storage backend: {self.storage_backend}")
                return False
                
        except Exception as e:
            logger.error(f"Error deleting file: {e}")
            return False


# Global media handler instance
_media_handler: Optional[MediaHandler] = None


def get_media_handler() -> MediaHandler:
    """Get the global media handler instance."""
    global _media_handler
    if _media_handler is None:
        _media_handler = MediaHandler()
    return _media_handler

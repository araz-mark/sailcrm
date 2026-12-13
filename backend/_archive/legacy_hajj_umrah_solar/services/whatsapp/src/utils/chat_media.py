"""Media rules for WhatsApp chat attachments.

The inbox lets an agent send images and documents (PDF, Word, Excel, CSV) in
either direction. WhatsApp/Gupshup only understands four outbound payloads
(``image``, ``file``, ``audio``, ``video``) and rejects unknown extensions, so
the mapping lives here instead of being re-derived in every caller.
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path
from typing import Optional, Set, Tuple

IMAGE_EXTENSIONS: Set[str] = {"jpg", "jpeg", "png", "gif", "webp"}
DOCUMENT_EXTENSIONS: Set[str] = {
    "pdf",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "csv",
    "txt",
    "ppt",
    "pptx",
}
AUDIO_EXTENSIONS: Set[str] = {"ogg", "mp3", "m4a", "aac", "amr", "webm"}

CHAT_ATTACHMENT_EXTENSIONS: Set[str] = (
    IMAGE_EXTENSIONS | DOCUMENT_EXTENSIONS | AUDIO_EXTENSIONS
)

# WhatsApp renders only JPEG/PNG inside the bubble; anything else (gif, webp)
# is delivered as a document so the customer still receives the file.
INLINE_IMAGE_EXTENSIONS: Set[str] = {"jpg", "jpeg", "png"}

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENT_MB = MAX_ATTACHMENT_BYTES // (1024 * 1024)

EXTENSION_CONTENT_TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
    "pdf": "application/pdf",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
    "txt": "text/plain",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "ogg": "audio/ogg",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "amr": "audio/amr",
    "webm": "audio/webm",
}

CONTENT_TYPE_EXTENSIONS = {mime: ext for ext, mime in EXTENSION_CONTENT_TYPES.items()}

_UNSAFE_NAME_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def extension_of(filename: Optional[str]) -> str:
    """Return the lowercase extension without the dot (``""`` when absent)."""
    if not filename:
        return ""
    return Path(str(filename).strip()).suffix.lower().lstrip(".")


def sanitize_filename(filename: Optional[str], fallback: str = "attachment") -> str:
    """Return a storage-safe filename that keeps its readable stem and suffix."""
    raw = Path(str(filename or "").strip().replace("\\", "/")).name
    if not raw:
        return fallback
    stem, suffix = Path(raw).stem, Path(raw).suffix.lower()
    safe_stem = _UNSAFE_NAME_CHARS.sub("_", stem).strip("._-") or fallback
    safe_suffix = _UNSAFE_NAME_CHARS.sub("", suffix.replace(".", ""))
    return f"{safe_stem}.{safe_suffix}" if safe_suffix else safe_stem


def normalize_content_type(
    content_type: Optional[str],
    filename: Optional[str],
) -> str:
    """Resolve a usable MIME type from the declared type, then the extension."""
    declared = (content_type or "").split(";")[0].strip().lower()
    if declared and declared != "application/octet-stream":
        return declared
    guessed, _ = mimetypes.guess_type(filename or "")
    if guessed:
        return guessed
    mapped = EXTENSION_CONTENT_TYPES.get(extension_of(filename))
    return mapped or "application/octet-stream"


def extension_for_content_type(content_type: Optional[str]) -> str:
    """Best-effort extension for a MIME type seen on an inbound payload."""
    declared = (content_type or "").split(";")[0].strip().lower()
    if not declared:
        return ""
    if declared in CONTENT_TYPE_EXTENSIONS:
        return CONTENT_TYPE_EXTENSIONS[declared]
    guessed = mimetypes.guess_extension(declared) or ""
    return guessed.lstrip(".")


def attachment_message_type(
    filename: Optional[str],
    content_type: Optional[str] = None,
) -> str:
    """Classify an attachment as ``image``, ``document`` or ``audio``."""
    ext = extension_of(filename) or extension_for_content_type(content_type)
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    mime = normalize_content_type(content_type, filename)
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("audio/"):
        return "audio"
    return "document"


def gupshup_media_type(message_type: str, filename: Optional[str] = None) -> str:
    """Map an inbox message type onto a Gupshup media payload type."""
    normalized = (message_type or "").strip().lower()
    if normalized in {"audio", "voice"}:
        return "audio"
    if normalized != "image":
        return "file"
    ext = extension_of(filename)
    # No extension at all: trust the caller's ``image`` type.
    return "image" if (not ext or ext in INLINE_IMAGE_EXTENSIONS) else "file"


def require_supported_attachment(
    filename: Optional[str],
    content_type: Optional[str] = None,
    size_bytes: Optional[int] = None,
) -> str:
    """Validate a chat attachment and return its normalized MIME type.

    Raises:
        ValueError: when the extension is unsupported or the file is too large.
    """
    if size_bytes is not None and size_bytes <= 0:
        raise ValueError("The selected file is empty.")
    if size_bytes is not None and size_bytes > MAX_ATTACHMENT_BYTES:
        raise ValueError(f"Files up to {MAX_ATTACHMENT_MB} MB can be sent in chat.")

    ext = extension_of(filename) or extension_for_content_type(content_type)
    if not ext:
        raise ValueError("The selected file has no extension to identify its type.")
    if ext not in CHAT_ATTACHMENT_EXTENSIONS:
        allowed = ", ".join(sorted(CHAT_ATTACHMENT_EXTENSIONS))
        raise ValueError(f"Unsupported attachment type '.{ext}'. Allowed: {allowed}.")
    return normalize_content_type(content_type, filename)


def split_filename_and_type(filename: Optional[str]) -> Tuple[str, str]:
    """Return ``(readable_stem, extension)`` for display labels."""
    raw = Path(str(filename or "").strip()).name
    return (Path(raw).stem or raw, extension_of(raw))

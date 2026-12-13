"""Normalize browser recordings to WhatsApp/Gupshup-compatible audio."""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
from typing import Optional, Tuple

from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

# Gupshup session audio: aac, mp4, amr, mpeg, ogg; codecs=opus (not raw webm).
_GUPSHUP_READY_PREFIXES = (
    "audio/ogg",
    "audio/mpeg",
    "audio/mp3",
    "audio/mp4",
    "audio/aac",
    "audio/amr",
    "audio/x-m4a",
)


def _ffmpeg_bin() -> Optional[str]:
    return shutil.which("ffmpeg")


def _ensure_filename(filename: str, ext: str) -> str:
    stem = Path(filename or "voice").stem or "voice"
    return f"{stem}{ext}"


async def convert_webm_to_ogg_opus(content: bytes) -> bytes:
    """Remux/transcode WebM Opus to Ogg Opus via ffmpeg."""
    ffmpeg = _ffmpeg_bin()
    if not ffmpeg:
        raise RuntimeError(
            "ffmpeg is required to convert browser voice recordings to Ogg Opus. "
            "Rebuild the API image so ffmpeg is installed."
        )

    def _run() -> bytes:
        with tempfile.TemporaryDirectory(prefix="wa_audio_") as tmp:
            src = Path(tmp) / "input.webm"
            dst = Path(tmp) / "output.ogg"
            src.write_bytes(content)
            import subprocess

            proc = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-i",
                    str(src),
                    "-vn",
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "32k",
                    str(dst),
                ],
                capture_output=True,
                check=False,
            )
            if proc.returncode != 0 or not dst.exists():
                stderr = (proc.stderr or b"").decode("utf-8", errors="replace")[:500]
                raise RuntimeError(f"ffmpeg failed converting voice note: {stderr}")
            return dst.read_bytes()

    return await asyncio.to_thread(_run)


async def normalize_whatsapp_audio(
    content: bytes,
    content_type: str,
    filename: str,
) -> Tuple[bytes, str, str]:
    """
    Return ``(bytes, content_type, filename)`` suitable for WhatsApp audio send.

    Browser ``MediaRecorder`` often produces ``audio/webm`` which Gupshup rejects;
    those blobs are converted to ``audio/ogg; codecs=opus``.
    """
    ct = (content_type or "application/octet-stream").lower().strip()
    name = (filename or "voice.ogg").strip() or "voice.ogg"
    lower_name = name.lower()

    if ct.startswith(_GUPSHUP_READY_PREFIXES) or lower_name.endswith(
        (".ogg", ".mp3", ".mp4", ".m4a", ".aac", ".amr")
    ):
        if "ogg" in ct or lower_name.endswith(".ogg"):
            return content, "audio/ogg; codecs=opus", _ensure_filename(name, ".ogg")
        if "mpeg" in ct or "mp3" in ct or lower_name.endswith(".mp3"):
            return content, "audio/mpeg", _ensure_filename(name, ".mp3")
        if "mp4" in ct or "m4a" in ct or lower_name.endswith((".mp4", ".m4a")):
            return content, "audio/mp4", _ensure_filename(name, ".m4a")
        if "aac" in ct or lower_name.endswith(".aac"):
            return content, "audio/aac", _ensure_filename(name, ".aac")
        if "amr" in ct or lower_name.endswith(".amr"):
            return content, "audio/amr", _ensure_filename(name, ".amr")
        return content, ct, name

    if "webm" in ct or lower_name.endswith(".webm"):
        converted = await convert_webm_to_ogg_opus(content)
        logger.info(
            "whatsapp.audio.converted_webm_to_ogg bytes_in=%s bytes_out=%s",
            len(content),
            len(converted),
        )
        return converted, "audio/ogg; codecs=opus", _ensure_filename(name, ".ogg")

    raise ValueError(
        "Unsupported audio format for WhatsApp. "
        "Use Ogg Opus, MP3, AAC/M4A, or AMR (browser WebM is auto-converted when ffmpeg is available)."
    )

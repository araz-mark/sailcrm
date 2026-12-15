"""Signature verification for Calendly webhook deliveries.

Calendly signs every delivery with a header shaped like::

    Calendly-Webhook-Signature: t=1734180000,v1=5f2b...

``v1`` is the hex HMAC-SHA256 of ``f"{t}.".encode() + raw_body`` keyed with the
``signing_key`` supplied when the subscription was created. The header may
carry several ``v1`` values during a key rotation, so any matching digest
passes. A timestamp outside ``tolerance_seconds`` is rejected as a replay.

The body must be the exact bytes received — re-serialising the parsed JSON
changes the digest, so the webhook endpoint reads ``await request.body()``
before touching the payload.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import List, Optional, Tuple

# Calendly retries for a short while; five minutes is generous enough for a
# delayed delivery and tight enough that a captured request stops working.
DEFAULT_TOLERANCE_SECONDS = 300


def parse_signature_header(
    header: Optional[str],
) -> Tuple[Optional[int], List[str]]:
    """Split ``t=...,v1=...`` into the timestamp and every ``v1`` digest."""
    if not header:
        return None, []
    timestamp: Optional[int] = None
    signatures: List[str] = []
    for part in header.split(","):
        piece = part.strip()
        if not piece or "=" not in piece:
            continue
        key, value = piece.split("=", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "t":
            try:
                timestamp = int(value)
            except ValueError:
                return None, []
        elif key == "v1" and value:
            signatures.append(value.lower())
    return timestamp, signatures


def verify_signature(
    signing_key: str,
    header: Optional[str],
    raw_body: bytes,
    *,
    tolerance_seconds: Optional[int] = DEFAULT_TOLERANCE_SECONDS,
    now: Optional[float] = None,
) -> bool:
    """Return ``True`` only when ``header`` signs ``raw_body`` with ``signing_key``.

    Never raises on malformed input: a bad header, missing key or stale
    timestamp all simply fail verification so the endpoint can answer 401.
    """
    key = (signing_key or "").strip()
    if not key:
        return False
    timestamp, signatures = parse_signature_header(header)
    if timestamp is None or not signatures:
        return False
    if tolerance_seconds is not None:
        current = time.time() if now is None else now
        if abs(current - timestamp) > tolerance_seconds:
            return False
    signed_payload = f"{timestamp}.".encode("utf-8") + (raw_body or b"")
    expected = hmac.new(
        key.encode("utf-8"), signed_payload, hashlib.sha256
    ).hexdigest()
    return any(hmac.compare_digest(expected, candidate) for candidate in signatures)

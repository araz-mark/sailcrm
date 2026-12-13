"""Inspect or widen the Supabase Storage MIME whitelist used for chat media.

Supabase rejects any upload whose ``content-type`` is missing from the bucket's
``allowed_mime_types``. That is why images and PDFs store fine while Word/Excel
attachments fail with ``invalid_mime_type`` in both directions: outbound uploads
from the composer and inbound media pulled from the Gupshup webhook.

Inspect the bucket (read-only):

    python -m backend.scripts.ensure_supabase_bucket_mime_types

Merge the chat attachment types into the bucket configuration:

    python -m backend.scripts.ensure_supabase_bucket_mime_types --apply

Prove the bucket accepts the types chat needs by uploading a throwaway object:

    python -m backend.scripts.ensure_supabase_bucket_mime_types --verify

Run from the repository root (the directory that contains ``backend``) so the
application config loader resolves ``.env.<APP_ENVIRONMENT>``.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.libs.common.config import get_config

# Every type the inbox can send or receive (see whatsapp/src/utils/chat_media.py).
CHAT_MIME_TYPES: Sequence[str] = (
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "text/csv",
    "text/plain",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "audio/ogg",
    "audio/mpeg",
    "audio/mp4",
    "audio/aac",
    "audio/amr",
    "audio/webm",
)


def _merge(current: Optional[List[str]], required: Sequence[str]) -> Optional[List[str]]:
    """Return ``current`` plus any missing type; ``None`` means "allow all"."""
    if current is None:
        return None
    if any(item in {"*", "*/*"} for item in current):
        return list(current)

    merged = list(current)
    for mime in required:
        if mime not in merged:
            merged.append(mime)
    return merged


def _request(
    method: str,
    url: str,
    headers: Dict[str, str],
    payload: Optional[Dict[str, Any]] = None,
) -> Tuple[int, Any]:
    """Call the Storage REST API; returns ``(status, parsed_body_or_text)``."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8") or "{}"
            return response.status, json.loads(body)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")[:300]
    except urllib.error.URLError as exc:
        return 0, str(exc.reason)


PROBE_TYPES: Sequence[str] = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "text/csv",
)


def _probe(base_url: str, bucket_name: str, headers: Dict[str, str]) -> int:
    """Upload and delete a 1-byte object per type to prove the whitelist works."""
    failures = 0
    object_url = f"{base_url}/storage/v1/object/{bucket_name}"
    for index, mime in enumerate(PROBE_TYPES):
        object_key = f"_mime_probe_{index}"
        status, body = _request(
            "POST",
            f"{object_url}/{object_key}",
            {**headers, "Content-Type": mime, "x-upsert": "true"},
            {},
        )
        if status not in (200, 201):
            failures += 1
            print(f"  REJECTED {mime} -> {status} {body}")
            continue
        print(f"  accepted {mime}")
        _request("DELETE", f"{object_url}/{object_key}", headers)
    return 1 if failures else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the merged MIME list back to the bucket",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Upload and remove a probe object per chat MIME type",
    )
    args = parser.parse_args(argv)

    cfg = get_config()
    base_url = (cfg.supabase_storage.url or "").strip().rstrip("/")
    bucket_name = (cfg.supabase_storage.storage_bucket or "").strip()
    api_key = (cfg.database.service_key or "").strip()

    if not base_url or not bucket_name or not api_key:
        print("SUPABASE_URL / SUPABASE_STORAGE_BUCKET / DB_SERVICE_KEY are required.")
        return 1

    bucket_url = f"{base_url}/storage/v1/bucket/{bucket_name}"
    headers = {"apikey": api_key, "Authorization": f"Bearer {api_key}"}

    if args.verify:
        return _probe(base_url.rstrip("/"), bucket_name, headers)

    status, info = _request("GET", bucket_url, headers)
    if status != 200 or not isinstance(info, dict):
        print(f"GET {bucket_url} -> {status}: {info}")
        return 1

    current = info.get("allowed_mime_types")
    print(f"bucket            : {bucket_name}")
    print(f"public            : {info.get('public')}")
    print(f"file_size_limit   : {info.get('file_size_limit')} bytes")
    print(f"allowed_mime_types: {json.dumps(current, indent=2)}")

    merged = _merge(current, CHAT_MIME_TYPES)
    if merged is None:
        print("\nBucket already accepts every MIME type; nothing to change.")
        return 0

    added = [mime for mime in merged if mime not in (current or [])]
    if not added:
        print("\nAll chat attachment types are already allowed.")
        return 0

    print(f"\nMissing types ({len(added)}):")
    for mime in added:
        print(f"  + {mime}")

    if not args.apply:
        print("\nDry run. Re-run with --apply to update the bucket.")
        return 0

    payload = {
        "id": info.get("id") or bucket_name,
        "name": info.get("name") or bucket_name,
        "public": bool(info.get("public")),
        "file_size_limit": info.get("file_size_limit"),
        "allowed_mime_types": merged,
    }
    status, updated = _request(
        "PUT",
        bucket_url,
        {**headers, "Content-Type": "application/json"},
        payload,
    )
    if status not in (200, 201):
        print(f"PUT {bucket_url} -> {status}: {updated}")
        return 1

    status, verified = _request("GET", bucket_url, headers)
    if status != 200 or not isinstance(verified, dict):
        print(f"Bucket updated but verification read failed: {status} {verified}")
        return 1

    print("\nUpdated allowed_mime_types:")
    print(json.dumps(verified.get("allowed_mime_types"), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Content-addressed manifest of a built site.

`dist/site-manifest.json` is uploaded with every deploy and is what makes
incremental publishing possible: the CMS worker compares it with the freshly
rendered files and uploads only what actually changed.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

MANIFEST_NAME = "site-manifest.json"


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(root: Path, *, site_url: str, pages: list[str]) -> dict[str, Any]:
    """Hash every built file under `root`, except the manifest itself."""
    files: dict[str, Any] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name == MANIFEST_NAME:
            continue
        rel = path.relative_to(root).as_posix()
        files[rel] = {"sha256": file_digest(path), "bytes": path.stat().st_size}

    return {
        "site_url": site_url,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generated_on": date.today().isoformat(),
        "pages": sorted(pages),
        "files": files,
    }


def write_manifest(root: Path, manifest: dict[str, Any]) -> Path:
    target = root / MANIFEST_NAME
    target.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return target


def read_manifest(root: Path) -> dict[str, Any]:
    target = root / MANIFEST_NAME
    if not target.exists():
        return {}
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

"""Load the developer environment file before any test imports the app config.

``backend/libs/common/config.py`` instantiates ``Config()`` at import time, and
``DatabaseConfig`` refuses to build without ``DB_*`` variables. Without this the
collection of any test that touches config fails before a single assertion runs.

The lookup mirrors ``scripts/calendly_probe.py``: the app config expects
``.env.<environment>`` at the repo root, while this workspace keeps its files in
``backend/``. Process environment always wins, so CI can skip the files entirely.
"""

import os
from pathlib import Path
from typing import Optional

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_env_file() -> Optional[Path]:
    from dotenv import load_dotenv

    environment = os.environ.get("APP_ENVIRONMENT", "development").strip() or "development"
    candidates = (
        _REPO_ROOT / f".env.{environment}",
        _REPO_ROOT / "backend" / f"env.{environment}",
        _REPO_ROOT / "backend" / f".env.{environment}",
        _REPO_ROOT / ".env.local",
    )
    for candidate in candidates:
        if candidate.is_file():
            # override=False: a variable already in the process environment (CI,
            # a shell export) must never be replaced by the file.
            load_dotenv(candidate, override=False)
            return candidate
    return None


_ENV_FILE = _load_env_file()

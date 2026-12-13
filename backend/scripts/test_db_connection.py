#!/usr/bin/env python3
"""
Verify PostgreSQL connectivity using the same env files as the app.

Usage (from repo root):
  python backend/scripts/test_db_connection.py              # full pool + health (needs valid Config / DB_SERVICE_KEY)
  python backend/scripts/test_db_connection.py --minimal    # only DB_DATABASE_URL / DATABASE_URL + SELECT 1

Does not print passwords or JWTs; only logs connection target host/path after '@'.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlparse, urlencode, urlunparse

# Repo root (parent of backend/)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def _ensure_app_environment_from_env_files() -> None:
    """Set APP_ENVIRONMENT from first existing root ``.env.*`` unless already set."""
    if os.environ.get("APP_ENVIRONMENT"):
        return
    for candidate in (".env.development", ".env.staging", ".env.production"):
        path = _PROJECT_ROOT / candidate
        if path.exists():
            os.environ["APP_ENVIRONMENT"] = candidate.replace(".env.", "")
            print(f"[*] Detected APP_ENVIRONMENT={os.environ['APP_ENVIRONMENT']} ({path})")
            return
    print("[FAIL] No .env.development / .env.staging / .env.production in project root.")
    sys.exit(1)


def _parse_env_file(path: Path) -> None:
    """Basic KEY=VALUE loader (no multiline values). Used if python-dotenv is missing."""
    text = path.read_text(encoding="utf-8")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, _, rest = line.partition("=")
        key = key.strip()
        val = rest.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if key:
            os.environ.setdefault(key, val)


def _load_root_dotenv() -> Path | None:
    """Load ``.env.{APP_ENVIRONMENT}`` into the process."""
    env_name = os.environ.get("APP_ENVIRONMENT", "development")
    env_path = _PROJECT_ROOT / f".env.{env_name}"
    if env_path.exists():
        try:
            from dotenv import load_dotenv

            load_dotenv(env_path)
            print(f"[OK] Loaded {env_path} (python-dotenv)")
        except ImportError:
            _parse_env_file(env_path)
            print(f"[OK] Loaded {env_path} (built-in parser; pip install python-dotenv for full support)")
        return env_path
    print(f"[WARN] Missing {env_path}; using existing environment variables only")
    return None


def _merge_ssl_connection_url(url: str, connect_timeout_s: int = 10) -> str:
    """Match backend/libs/common/config.py behavior: SSL for remote hosts."""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    is_local = host in ("localhost", "127.0.0.1", "::1") or host.endswith(".internal")
    q = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if not is_local:
        if q.get("sslmode", "").lower() in ("disable", "allow", "prefer", ""):
            q["sslmode"] = "require"
        elif "sslmode" not in q:
            q["sslmode"] = "require"
    q.setdefault("connect_timeout", str(connect_timeout_s))
    new_query = urlencode(q)
    return urlunparse(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment)
    )


def minimal_postgres_test() -> bool:
    """Single synchronous connection using URL env only (no full Config)."""
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        print("[FAIL] Install psycopg[binary] or psycopg.")
        return False

    raw = (os.environ.get("DB_DATABASE_URL") or os.environ.get("DATABASE_URL") or "").strip()
    if not raw:
        print("[FAIL] DB_DATABASE_URL or DATABASE_URL is not set after loading .env.*")
        return False

    safe_tail = raw.split("@", 1)[-1] if "@" in raw else "***"
    print(f"[*] Target postgresql://***@{safe_tail}")

    conninfo = _merge_ssl_connection_url(raw)
    try:
        with psycopg.connect(conninfo, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 AS ok, current_database() AS db, current_user AS db_user, version() AS pg_version"
                )
                row = cur.fetchone()
        assert row is not None
        print(f"[OK] Connected. database={row['db']} db_user={row['db_user']}")
        ver = (row["pg_version"] or "").split(",")[0]
        print(f"[OK] {ver}")
        return True
    except Exception as exc:
        print(f"[FAIL] Connection error: {exc}")
        print("[*] Check DB_USER / DB_PASSWORD / DB_HOST / DB_PORT (or URL), Supabase pooler, and sslmode=require.")
        return False


async def full_stack_test() -> bool:
    """Use DatabaseConnection pool + health check (requires Config validators e.g. DB_SERVICE_KEY)."""
    db_conn = None
    print("[*] Full stack test (Config + pool)")
    print("=" * 50)

    try:
        from backend.libs.db.connection import cleanup_database, get_database_connection, check_database_health
        from backend.libs.common.config import get_config

        cfg = get_config()
        db_config = cfg.database

        print("[*] Resolved DB settings:")
        print(f"    host={db_config.host!r} port={db_config.port} dbname={db_config.dbname!r} user={db_config.user!r}")

        url_full = db_config.get_connection_url()
        safe_tail = url_full.split("@", 1)[-1] if "@" in url_full else "***"
        print(f"[*] Connection URL tail: ***@{safe_tail}")

        db_conn = await get_database_connection()

        async with db_conn.get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT NOW() AS ts, version() AS pg_version")
                result = await cur.fetchone()
            print("[OK] Query succeeded.")
            print(f"    server_time={result['ts']}")
            print(f"    {(result['pg_version'] or '').split(',')[0]}")

        health = await check_database_health()
        print(f"[OK] Health status={health.get('status')} database={health.get('database')}")

        return True
    except Exception as exc:
        print(f"[FAIL] {exc}")
        print("[*] Tip: try --minimal if Config fails (e.g. missing SUPABASE_SECRET_KEY / DB_SERVICE_KEY).")
        return False
    finally:
        try:
            await cleanup_database(wait_for_connections=False, timeout=10.0)
        except Exception:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Test PostgreSQL / Supabase connectivity.")
    parser.add_argument(
        "--minimal",
        action="store_true",
        help="Only use DB_DATABASE_URL or DATABASE_URL + psycopg (skip full Config/pool).",
    )
    args = parser.parse_args()

    _ensure_app_environment_from_env_files()
    _load_root_dotenv()

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    if args.minimal:
        ok = minimal_postgres_test()
        sys.exit(0 if ok else 1)

    sys.path.insert(0, str(_PROJECT_ROOT))
    ok = asyncio.run(full_stack_test())
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

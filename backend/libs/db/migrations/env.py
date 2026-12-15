import asyncio
import os
import sys
from logging.config import fileConfig
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config
from alembic import context

# Add the parent directory to the Python path so we can import 'backend'
# Get the absolute path to the parent directory of backend
parent_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.."))
sys.path.insert(0, parent_path)

# Debug: Print the path being added (remove in production)
# print(f"DEBUG: Adding to Python path: {parent_path}")
# print(f"DEBUG: Current working directory: {os.getcwd()}")
# print(f"DEBUG: Python path: {sys.path[:3]}")

# Import your models — every ORM module must be imported here or autogenerate
# silently ignores its tables (it only reads ``Base.metadata``).
#
# Legacy Hajj & Umrah / solar-CRM models (tenant, branch, subscription, lead,
# package catalogue, WhatsApp, chatbot engine) live in
# backend/_archive/legacy_hajj_umrah_solar/ and are intentionally not registered.
from backend.libs.contracts.models.base import Base
from backend.libs.contracts.models.user import User  # noqa: F401 — register ORM metadata
from backend.libs.contracts.models.form_submission import FormSubmission  # noqa: F401
from backend.libs.contracts.models.lead import Lead  # noqa: F401
from backend.libs.contracts.models.notification import (  # noqa: F401 — register ORM metadata
    Notification,
)
from backend.libs.contracts.models.booking import (  # noqa: F401 — register ORM metadata
    Booking,
    BookingDraft,
    BookingQuestionAnswer,
    CalendlyWebhookEvent,
)
from backend.libs.contracts.models.newsletter import (  # noqa: F401 — register ORM metadata
    NewsletterSubscriber,
)
from backend.libs.contracts.models.tracking import (  # noqa: F401 — register ORM metadata
    AdConversionSyncEvent,
    FormSubmissionAttribution,
    LeadVisitorLink,
    TrackingConsentEvent,
    TrackingEvent,
    TrackingMarketingTouch,
    TrackingPageView,
    TrackingSectionEngagement,
    TrackingSession,
    TrackingVisitor,
)

# New website domains (cms, pricing, site_analytics, consent, marketing,
# chatbot_context) register their models here as each one is implemented.
# ``lead`` depends on ``form_submission`` and ``user``, so both must stay
# imported above it.

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def _to_asyncpg_url(url: str) -> str:
    """
    asyncpg does not accept libpq query params like ``sslmode`` or ``connect_timeout``;
    SQLAlchemy passes unknown URL query keys to ``asyncpg.connect()``, which raises.
    Strip those and map remote TLS intent to ``ssl=true`` (asyncpg / SQLAlchemy).
    """
    if not url:
        return url
    u = url.strip()
    if u.startswith("postgresql://"):
        u = u.replace("postgresql://", "postgresql+asyncpg://", 1)
    if not u.startswith("postgresql+asyncpg://"):
        return u

    parsed = urlparse(u)
    host = (parsed.hostname or "").lower()
    is_local = host in ("localhost", "127.0.0.1", "::1") or host.endswith(".internal")

    pairs: list[tuple[str, str]] = []
    for key, val in parse_qsl(parsed.query, keep_blank_values=True):
        lk = key.lower()
        if lk in ("sslmode", "connect_timeout"):
            continue
        if lk == "ssl" and val.lower() in ("true", "1", "yes"):
            # asyncpg parses ``ssl`` like ``sslmode``; boolean strings are invalid.
            pairs.append((key, "require"))
        else:
            pairs.append((key, val))

    keys_lower = {k.lower() for k, _ in pairs}
    # Remote hosts (e.g. Supabase): TLS on (asyncpg ``ssl=require``, not libpq ``sslmode``).
    if not is_local and "ssl" not in keys_lower:
        pairs.append(("ssl", "require"))

    new_query = urlencode(pairs) if pairs else ""
    return urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            new_query,
            parsed.fragment,
        )
    )


def get_url():
    """Get database URL from configuration system (asyncpg-safe query string)."""
    # First try environment variable (for direct override)
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return _to_asyncpg_url(database_url)

    # Try environment variables directly
    db_url = os.getenv("DB_DATABASE_URL")
    if db_url:
        return _to_asyncpg_url(db_url)

    # Use your existing config system
    try:
        from backend.libs.common.config import get_config

        config_obj = get_config()
        url = config_obj.database.get_connection_url()
        return _to_asyncpg_url(url)
    except Exception as e:
        raise RuntimeError(f"Could not load database configuration: {e}")


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        # Lets each revision use its own transaction; required for migrations that use
        # autocommit_block() (e.g. PostgreSQL ALTER TYPE ... ADD VALUE before using the new label).
        transaction_per_migration=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    # Set the database URL in the configuration
    config.set_main_option("sqlalchemy.url", get_url())

    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

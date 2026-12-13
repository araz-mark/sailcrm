"""
Database configuration using SQLAlchemy AsyncSession.
"""
from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from backend.libs.common.config import get_config

config = get_config()

# Adapt connection URL for psycopg (Async)
# sqlalchemy 2.0+ with "postgresql+psycopg://" works with psycopg 3.
db_url = config.database.get_connection_url()
if db_url.startswith("postgresql://"):
    db_url = db_url.replace("postgresql://", "postgresql+psycopg://")

engine = create_async_engine(
    db_url,
    echo=config.application.debug,
    future=True,
    # connection_args={"options": "-c timezone=utc"} # optional
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False
)

async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependency for getting async session"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

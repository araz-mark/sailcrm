"""
Database connection management for Supabase PostgreSQL.
Handles connection pooling for the single-company website database.
"""

import asyncio
import os
import sys
import logging

# Required for Psycopg async on Windows (ProactorEventLoop incompatible)
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
import time
from typing import TYPE_CHECKING, Optional, Dict, Any, AsyncGenerator
from urllib.parse import urlparse
from contextlib import asynccontextmanager
import psycopg
from psycopg import AsyncConnection
from psycopg.pq import TransactionStatus
from psycopg_pool import AsyncConnectionPool

from backend.libs.common.config import get_config

if TYPE_CHECKING:
    from backend.libs.common.config import DatabaseConfig

logger = logging.getLogger(__name__)


def _log_supabase_connection_profile(database_config: "DatabaseConfig") -> None:
    """Log which Supabase API/JWT env sources are active (never logs secret values).

    PostgreSQL connections use only ``user`` / ``password`` / host / URL; publishable,
    secret, and legacy JWT credentials apply to Supabase HTTP APIs and JWT verification.
    """
    using_platform_secret = bool(
        database_config.supabase_secret_key and database_config.supabase_secret_key.strip()
    )
    elevated_source = (
        "SUPABASE_SECRET_KEY" if using_platform_secret else "DB_SERVICE_KEY_legacy_service_role_jwt"
    )
    publishable = (
        "configured"
        if database_config.effective_publishable_key
        else "unset"
    )
    jwt_legacy = "configured" if database_config.effective_jwt_secret else "unset"
    logger.info(
        "[INIT] Supabase credential profile: elevated=%s publishable=%s legacy_jwt_secret=%s "
        "(Postgres pool: DB URL / user / password only)",
        elevated_source,
        publishable,
        jwt_legacy,
    )

# Global connection pool
_connection_pool: Optional[AsyncConnectionPool] = None

# Track active connections for proper cleanup
_active_connections: set = set()

# Errors that mean the socket died rather than the statement being wrong; the
# retry loop discards that connection and checks out a fresh one.
_CONNECTION_LOST_MARKERS = (
    "connection is lost",
    "connection is closed",
    "server closed the connection",
    "ssl connection has been closed",
    "consuming input failed",
    "connection reset",
    "broken pipe",
    "terminating connection",
)


def _is_connection_lost(error: BaseException) -> bool:
    message = str(error).lower()
    return any(marker in message for marker in _CONNECTION_LOST_MARKERS)


class DatabaseConnection:
    """Database connection manager for Supabase."""
    
    def __init__(self):
        """Initialize database connection manager."""
        self.config = get_config()
        self.pool: Optional[AsyncConnectionPool] = None
        self._initialized = False
        self._closing = False
        self._active_connection_count = 0
    
    async def initialize(self) -> None:
        """Initialize the database connection pool."""
        if self._initialized:
            return
        
        try:
            # Get database configuration
            db_config = self.config.database
            _log_supabase_connection_profile(db_config)

            # Log connection details (without password)
            connection_url_safe = db_config.get_connection_url().split('@')[-1] if '@' in db_config.get_connection_url() else "***"
            logger.info(f"[INIT] Initializing database connection pool to {connection_url_safe}")
            logger.info(f"[INIT] Pool settings: min_size=1, max_size={db_config.pool_size}, timeout={db_config.pool_timeout}s")
            
            # One warm connection (min_size=1) so the first request after an idle
            # spell does not pay a TLS + auth handshake to Tokyo; the pool opens
            # it in the background, so startup still never blocks on the database.
            # Configure connection timeouts to prevent idle connections from accumulating
            connection_max_age = db_config.pool_recycle if hasattr(db_config, 'pool_recycle') else 3600  # 1 hour default
            
            # Build connection URL with timeout parameters to prevent idle connections
            # These PostgreSQL parameters will be set for each connection
            connection_url = db_config.get_connection_url()
            _pu = urlparse(connection_url)
            logger.info(
                f"[INIT] DB TCP target host={_pu.hostname} port={_pu.port or 5432} "
                f"(ssl/query params not logged)"
            )

            self.pool = AsyncConnectionPool(
                conninfo=connection_url,
                min_size=1,  # Keep one connection warm (opened in the background)
                max_size=db_config.pool_size,
                timeout=db_config.pool_timeout,
                # Recycle connections after pool_recycle seconds (default 300s = 5 minutes)
                max_lifetime=db_config.pool_recycle,
                # Close connections that are idle for more than 2 minutes
                max_idle=120,
                kwargs={
                    "autocommit": False,
                    "row_factory": psycopg.rows.dict_row,
                    # Transaction pooler (:6543) cannot use prepared statements; session pooler (:5432) can.
                    # None is safe for both; avoids errors if you switch to transaction mode.
                    "prepare_threshold": None,
                    # Set PostgreSQL connection parameters to prevent idle connections
                    # statement_timeout: kills queries that run longer than 30 seconds
                    # idle_in_transaction_session_timeout: kills idle transactions after 1 minute (reduced from 5 min)
                    "options": "-c statement_timeout=30000 -c idle_in_transaction_session_timeout=60000"
                }
            )
            
            logger.info(f"[INIT] Pool configured with max_size={db_config.pool_size}, timeout={db_config.pool_timeout}s")
            logger.info(f"[INIT] Connection recycling: max_lifetime={db_config.pool_recycle}s (5min), max_idle=120s (2min)")
            logger.info(f"[INIT] Connection timeouts: statement_timeout=30s, idle_in_transaction_timeout=60s")
            
            # Test connection with retry logic.
            # Railway healthchecks run before this loop can finish (15s connect × 3 retries).
            # Skip the blocking probe there; the pool opens its warm connection in the background.
            skip_blocking_probe = bool(
                os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("RAILWAY_PROJECT_ID")
            )
            max_retries = 0 if skip_blocking_probe else 3
            retry_delay = 2  # seconds
            connection_test_passed = False

            if skip_blocking_probe:
                logger.info(
                    "[INIT] Railway detected — skipping blocking DB probe so the process can bind PORT"
                )

            for attempt in range(1, max_retries + 1):
                try:
                    logger.info(f"[INIT] Testing database connection (attempt {attempt}/{max_retries})...")
                    # Use direct connection for test, not pool connection
                    # This avoids pool exhaustion issues during startup
                    async with await psycopg.AsyncConnection.connect(
                        db_config.get_connection_url(),
                        row_factory=psycopg.rows.dict_row
                    ) as test_conn:
                        await test_conn.execute("SELECT 1")
                    logger.info("[OK] Database connection test successful")
                    connection_test_passed = True
                    break
                except Exception as conn_error:
                    if attempt < max_retries:
                        logger.warning(f"[WARN] Connection attempt {attempt} failed: {conn_error}")
                        logger.info(f"[INFO] Retrying in {retry_delay} seconds...")
                        await asyncio.sleep(retry_delay)
                        retry_delay *= 2  # Exponential backoff
                    else:
                        # Last attempt failed - log warning but don't fail startup
                        # The pool might work once idle connections are cleaned up
                        logger.warning(f"[WARN] Connection test failed after {max_retries} attempts. Last error: {conn_error}")
                        _pu = urlparse(db_config.get_connection_url())
                        _host = _pu.hostname or db_config.host or "?"
                        _port = _pu.port or db_config.port
                        logger.warning(f"[WARN] Database host: {_host}:{_port}")
                        logger.warning(f"[WARN] Database name: {db_config.dbname}")
                        logger.warning(f"[WARN] This might be due to connection pool exhaustion.")
                        logger.warning(f"[WARN] Please check PostgreSQL for idle connections and kill them if needed.")
                        logger.warning(f"[WARN] The application will continue, but database operations may fail until connections are freed.")
                        # Don't raise - allow application to start
                        # The pool will work once connections are available
            
            self._initialized = True
            logger.info("[OK] Database connection pool initialized successfully")
            
        except Exception as e:
            logger.error(f"[ERROR] Failed to initialize database connection pool: {e}")
            if self.pool:
                try:
                    await self.pool.close()
                except:
                    pass
                self.pool = None
            raise
    
    async def close(self, wait_for_connections: bool = True, timeout: float = 30.0) -> None:
        """
        Close the database connection pool.
        
        Args:
            wait_for_connections: If True, wait for active connections to finish before closing
            timeout: Maximum time to wait for connections to finish (seconds)
        """
        if not self.pool:
            return
        
        self._closing = True
        logger.info(f"[CLOSE] Closing database connection pool (wait_for_connections={wait_for_connections})")
        
        if wait_for_connections:
            # Wait for active connections to finish
            start_time = time.time()
            max_wait_time = timeout
            
            while self._active_connection_count > 0:
                elapsed = time.time() - start_time
                if elapsed >= max_wait_time:
                    logger.warning(
                        f"[CLOSE] Timeout waiting for {self._active_connection_count} active connections. "
                        f"Closing pool anyway after {elapsed:.2f}s"
                    )
                    break
                
                logger.info(
                    f"[CLOSE] Waiting for {self._active_connection_count} active connections to finish... "
                    f"(elapsed: {elapsed:.2f}s)"
                )
                await asyncio.sleep(0.5)  # Check every 500ms
        
        # Close the pool
        try:
            # Close all connections in the pool
            await self.pool.close()
            logger.info("[CLOSE] Connection pool closed successfully")
        except Exception as e:
            logger.error(f"[CLOSE] Error closing connection pool: {e}")
        finally:
            self.pool = None
            self._initialized = False
            self._closing = False
            self._active_connection_count = 0
            logger.info("[END] Database connection pool closed")
    
    @asynccontextmanager
    async def get_connection(self) -> AsyncGenerator[AsyncConnection, None]:
        """
        Get a database connection from the pool.

        Tracks active connections for proper cleanup.
        """
        if self._closing:
            raise RuntimeError("Database connection pool is closing. Cannot get new connections.")
        
        if not self._initialized:
            await self.initialize()
        
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized")
        
        max_retries = 2
        retry_count = 0
        conn_id = id(asyncio.current_task()) if asyncio.current_task() else None
        
        while True:
            try:
                async with self.pool.connection() as conn:
                    # Track active connection
                    self._active_connection_count += 1
                    if conn_id:
                        _active_connections.add(conn_id)
                    
                    try:
                        # A locally-closed socket costs nothing to detect. The old
                        # per-checkout ``SELECT 1`` probe cost a full round trip
                        # to the database on every request; the retry path below
                        # replaces a dead checkout with a fresh connection instead.
                        if conn.closed or conn.pgconn.transaction_status == TransactionStatus.UNKNOWN:
                            raise psycopg.OperationalError("connection is closed")
                        
                        yield conn
                        
                    except Exception as e:
                        logger.error(f"Database connection error: {e}")
                        # Only rollback if connection is still open
                        try:
                            if conn and not conn.closed:
                                await conn.rollback()
                        except Exception as rollback_error:
                            logger.warning(f"Failed to rollback connection: {rollback_error}")
                        raise
                    finally:
                        # Untrack active connection
                        self._active_connection_count = max(0, self._active_connection_count - 1)
                        if conn_id and conn_id in _active_connections:
                            _active_connections.remove(conn_id)
                    
                    break  # Success, exit retry loop
                                
            except Exception as pool_error:
                # Untrack connection on error
                self._active_connection_count = max(0, self._active_connection_count - 1)
                if conn_id and conn_id in _active_connections:
                    _active_connections.remove(conn_id)
                
                if retry_count < max_retries and _is_connection_lost(pool_error):
                    retry_count += 1
                    logger.info(f"Retrying connection from pool (attempt {retry_count}/{max_retries})")
                    await asyncio.sleep(0.2)
                    continue
                raise
    
    async def execute_query(
        self, 
        query: str, 
        params: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """Execute a database query."""
        async with self.get_connection() as conn:
            if params:
                result = await conn.execute(query, params)
            else:
                result = await conn.execute(query)
            return result
    
    async def fetch_one(
        self, 
        query: str, 
        params: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch one row from database."""
        async with self.get_connection() as conn:
            if params:
                result = await conn.fetchrow(query, params)
            else:
                result = await conn.fetchrow(query)
            return result
    
    async def fetch_all(
        self, 
        query: str, 
        params: Optional[Dict[str, Any]] = None,
    ) -> list[Dict[str, Any]]:
        """Fetch all rows from database."""
        async with self.get_connection() as conn:
            if params:
                result = await conn.fetch(query, params)
            else:
                result = await conn.fetch(query)
            return result


# Global database connection instance
_db_connection: Optional[DatabaseConnection] = None


async def get_database_connection() -> DatabaseConnection:
    """Get the global database connection instance."""
    global _db_connection
    
    if _db_connection is None:
        _db_connection = DatabaseConnection()
        await _db_connection.initialize()
    
    return _db_connection


async def close_database_connection(wait_for_connections: bool = True, timeout: float = 30.0) -> None:
    """
    Close the global database connection.
    
    Args:
        wait_for_connections: If True, wait for active connections to finish before closing
        timeout: Maximum time to wait for connections to finish (seconds)
    """
    global _db_connection
    
    if _db_connection:
        await _db_connection.close(wait_for_connections=wait_for_connections, timeout=timeout)
        _db_connection = None


@asynccontextmanager
async def get_db_connection(*, autocommit: bool = False) -> AsyncGenerator[AsyncConnection, None]:
    """Get a database connection from the global pool.

    Read-only paths pass ``autocommit=True``: with the pool's default
    ``autocommit=False`` psycopg sends ``BEGIN`` before the first statement and
    the pool rolls it back on return, two extra round trips for a query that
    never commits anything. The flag is restored before the connection goes
    back to the pool so writers keep their transaction semantics.
    """
    db_conn = await get_database_connection()
    async with db_conn.get_connection() as conn:
        if not autocommit:
            yield conn
            return
        await conn.set_autocommit(True)
        try:
            yield conn
        finally:
            try:
                if not conn.closed:
                    await conn.set_autocommit(False)
            except Exception as restore_error:  # pragma: no cover - broken sockets are discarded by the pool
                logger.warning(f"Failed to restore connection autocommit: {restore_error}")


# Dependency injection for FastAPI
async def get_db() -> AsyncGenerator[AsyncConnection, None]:
    """FastAPI dependency for database connection."""
    async with get_db_connection() as conn:
        yield conn


# Health check function
async def check_database_health() -> Dict[str, Any]:
    """Check database connection health with pool statistics."""
    try:
        db_conn = await get_database_connection()
        
        # Get pool statistics if available
        pool_stats = {}
        if db_conn.pool:
            try:
                # psycopg_pool provides pool stats
                pool_stats = {
                    "pool_size": db_conn.pool.size if hasattr(db_conn.pool, 'size') else None,
                    "pool_max_size": db_conn.config.pool_size,
                    "pool_timeout": db_conn.config.pool_timeout,
                    "active_connections": db_conn._active_connection_count,
                    "is_closing": db_conn._closing,
                }
                
                # Log pool status if there are many active connections
                if db_conn._active_connection_count > db_conn.config.pool_size * 0.8:
                    logger.warning(
                        f"[POOL] High connection usage: {db_conn._active_connection_count}/{db_conn.config.pool_size} "
                        f"({db_conn._active_connection_count / db_conn.config.pool_size * 100:.1f}%)"
                    )
            except Exception as stats_error:
                logger.debug(f"Could not get pool stats: {stats_error}")
        
        # Test connection
        async with db_conn.get_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT 1 as health_check, NOW() as current_time")
                result = await cur.fetchone()
            
        return {
            "status": "healthy",
            "database": "connected",
            "timestamp": result["current_time"] if result else None,
            "pool": pool_stats
        }
    except Exception as e:
        logger.error(f"Database health check failed: {e}")
        return {
            "status": "unhealthy",
            "database": "disconnected",
            "error": str(e)
        }


async def get_pool_statistics() -> Dict[str, Any]:
    """
    Get detailed connection pool statistics for monitoring.
    
    Returns:
        Dictionary with pool statistics including active connections, pool size, etc.
    """
    try:
        db_conn = await get_database_connection()
        
        stats = {
            "initialized": db_conn._initialized,
            "closing": db_conn._closing,
            "active_connections": db_conn._active_connection_count,
            "max_pool_size": db_conn.config.pool_size,
            "pool_timeout": db_conn.config.pool_timeout,
        }
        
        if db_conn.pool:
            try:
                # Try to get actual pool size if available
                if hasattr(db_conn.pool, 'size'):
                    stats["current_pool_size"] = db_conn.pool.size
                if hasattr(db_conn.pool, 'get_stats'):
                    stats["pool_stats"] = db_conn.pool.get_stats()
            except Exception as e:
                logger.debug(f"Could not get detailed pool stats: {e}")
        
        return stats
    except Exception as e:
        logger.error(f"Failed to get pool statistics: {e}")
        return {"error": str(e)}


# Initialize database connection on module import
async def initialize_database() -> None:
    """Initialize database connection on startup."""
    try:
        await get_database_connection()
        logger.info("[START] Database connection initialized")
    except Exception as e:
        logger.error(f"[ERROR] Failed to initialize database: {e}")
        raise


# Cleanup database connection on shutdown
async def cleanup_database(wait_for_connections: bool = True, timeout: float = 30.0) -> None:
    """
    Cleanup database connection on shutdown.
    
    Args:
        wait_for_connections: If True, wait for active connections to finish before closing
        timeout: Maximum time to wait for connections to finish (seconds)
    """
    try:
        await close_database_connection(wait_for_connections=wait_for_connections, timeout=timeout)
        logger.info("[END] Database connection cleaned up")
    except Exception as e:
        logger.error(f"[ERROR] Failed to cleanup database: {e}")

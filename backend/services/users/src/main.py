"""
Users Service Main Application
FastAPI application for user management microservice
"""

import os
import sys
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# Add project root to path
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../'))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import (
    AuthenticationException,
    AuthorizationException,
    BusinessLogicException,
    ErrorCode,
    HUPlatformException,
    InfrastructureException,
    ValidationException,
)
from backend.libs.common.logging import setup_logging, get_logger
from backend.libs.db.connection import initialize_database, cleanup_database
from backend.services.users.src.api.routers import router

# Initialize logging
setup_logging("users_service")
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    logger.info("[START] Starting Users Service...")
    
    try:
        await initialize_database()
        logger.info("[OK] Database connection initialized")
        yield
    except Exception as e:
        logger.error(f"[ERROR] Failed to initialize Users Service: {e}")
        raise
    finally:
        logger.info("[END] Shutting down Users Service...")
        try:
            await cleanup_database(wait_for_connections=True, timeout=30.0)
            logger.info("[OK] Cleanup completed")
        except Exception as e:
            logger.error(f"[ERROR] Error during cleanup: {e}")


# Create FastAPI app
app = FastAPI(
    title="Users Service",
    description="Staff account management for the SIAL Accountants website",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# Get configuration
config = get_config()

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.security.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routes
app.include_router(router)


# Routers raise typed domain exceptions, so the mapping has to exist here too:
# this service also boots standalone, where the gateway's handler never runs.
_STATUS_BY_EXCEPTION = (
    (AuthenticationException, status.HTTP_401_UNAUTHORIZED),
    (AuthorizationException, status.HTTP_403_FORBIDDEN),
    (InfrastructureException, status.HTTP_500_INTERNAL_SERVER_ERROR),
    (ValidationException, status.HTTP_400_BAD_REQUEST),
    (BusinessLogicException, status.HTTP_400_BAD_REQUEST),
)

_STATUS_BY_ERROR_CODE = {
    ErrorCode.RESOURCE_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    ErrorCode.RESOURCE_ALREADY_EXISTS: status.HTTP_409_CONFLICT,
}


@app.exception_handler(HUPlatformException)
async def platform_exception_handler(request: Request, exc: HUPlatformException):
    """Map typed domain exceptions to HTTP responses."""
    logger.warning(
        "Users request failed on %s %s: %s",
        request.method,
        request.url.path,
        exc.message,
    )
    status_code = status.HTTP_400_BAD_REQUEST
    for exception_type, mapped_status in _STATUS_BY_EXCEPTION:
        if isinstance(exc, exception_type):
            status_code = mapped_status
            break
    status_code = _STATUS_BY_ERROR_CODE.get(exc.error_code, status_code)
    return JSONResponse(status_code=status_code, content=exc.to_dict())


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "service": "users"}


if __name__ == "__main__":
    import uvicorn
    
    config = get_config()
    uvicorn.run(
        "main:app",
        host=config.microservice.service_host,
        port=config.microservice.service_port,
        reload=config.is_development(),
        log_level=config.observability.log_level.lower()
    )
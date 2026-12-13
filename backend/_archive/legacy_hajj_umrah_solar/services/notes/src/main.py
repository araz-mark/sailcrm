"""Notes microservice entrypoint."""

import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../"))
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
from backend.libs.common.logging import get_logger, setup_logging
from backend.libs.db.connection import cleanup_database, initialize_database
from backend.services.notes.src.api.routers import router

setup_logging("notes_service")
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    logger.info("[START] Starting Notes Service...")
    try:
        await initialize_database()
        logger.info("[OK] Database connection initialized")
        yield
    finally:
        logger.info("[END] Shutting down Notes Service...")
        try:
            await cleanup_database(wait_for_connections=True, timeout=30.0)
        except Exception as exc:
            logger.error("[ERROR] Notes service cleanup failed: %s", exc)


app = FastAPI(
    title="Notes Service",
    description="Internal CRM contact notes microservice",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

config = get_config()
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.security.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)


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
    """Map typed domain exceptions to HTTP responses.

    Mounted in-process by the gateway, which has its own handler, but this service
    also boots standalone - without this, a "note not found" would surface as 500.
    """
    logger.warning(
        "Notes request failed on %s %s: %s",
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
    return {"status": "healthy", "service": "notes"}


if __name__ == "__main__":
    import uvicorn

    cfg = get_config()
    uvicorn.run(
        "main:app",
        host=cfg.microservice.service_host,
        port=cfg.microservice.service_port,
        reload=cfg.is_development(),
        log_level=cfg.observability.log_level.lower(),
    )

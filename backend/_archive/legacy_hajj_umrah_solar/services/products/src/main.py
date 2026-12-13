"""
Products microservice — tenant product catalogue (panels and inverters today,
the other tabs as their handlers land).
"""

import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# .../backend/services/products/src/main.py → parents[4] == repo root (/app in Docker).
_app_root = Path(__file__).resolve().parents[4]
if str(_app_root) not in sys.path:
    sys.path.insert(0, str(_app_root))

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
from backend.services.products.src.api.routers import router

setup_logging("products_service")
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("[START] Starting Products Service...")
    try:
        await initialize_database()
        logger.info("[OK] Database connection initialized")
        yield
    except Exception as e:
        logger.error("[ERROR] Failed to start Products Service: %s", e)
        raise
    finally:
        logger.info("[END] Shutting down Products Service...")
        try:
            await cleanup_database(wait_for_connections=True, timeout=30.0)
            logger.info("[OK] Cleanup completed")
        except Exception as e:
            logger.error("[ERROR] Error during cleanup: %s", e)


app = FastAPI(
    title="Products Service",
    description="Tenant product catalogue: pricing, stock and category specifications",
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


# Most specific first: DatabaseException is an InfrastructureException, and a
# duplicate SKU is a BusinessLogicException that must surface as a 409 rather
# than a generic 400 the form would show next to the wrong field.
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
        "Products request failed on %s %s: %s",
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
    return {"status": "healthy", "service": "products"}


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

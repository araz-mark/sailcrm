"""Documents microservice entrypoint."""

import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../"))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from backend.libs.common.config import get_config
from backend.libs.common.logging import get_logger, setup_logging
from backend.libs.db.connection import cleanup_database, initialize_database
from backend.services.documents.src.api.routers import router

setup_logging("documents_service")
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    logger.info("[START] Starting Documents Service...")
    try:
        await initialize_database()
        logger.info("[OK] Database connection initialized")
        yield
    finally:
        logger.info("[END] Shutting down Documents Service...")
        try:
            await cleanup_database(wait_for_connections=True, timeout=30.0)
        except Exception as exc:
            logger.error("[ERROR] Documents service cleanup failed: %s", exc)


app = FastAPI(
    title="Documents Service",
    description="Client document metadata and Supabase Storage microservice",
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


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "service": "documents"}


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

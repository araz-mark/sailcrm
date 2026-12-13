"""
WhatsApp Service Main Application
FastAPI application for WhatsApp messaging microservice via Gupshup
"""

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

_app_root = Path(__file__).resolve().parents[4]
if str(_app_root) not in sys.path:
    sys.path.insert(0, str(_app_root))

from backend.libs.common.config import get_config
from backend.libs.common.logging import setup_logging, get_logger
from backend.libs.db.connection import initialize_database, cleanup_database
from backend.services.whatsapp.src.api.routers import router

setup_logging("whatsapp_service")
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    logger.info("[START] Starting WhatsApp Service...")
    stop_appointment_status_consumer = None
    try:
        await initialize_database()
        logger.info("[OK] Database connection initialized")
    except Exception as exc:
        logger.error(
            "[ERROR] Database init failed (service will start; /health may report issues): %s",
            exc,
        )

    consumer_enabled = os.getenv("WHATSAPP_APPOINTMENT_STATUS_CONSUMER_ENABLED", "true").strip().lower()
    if consumer_enabled in ("1", "true", "yes", "on"):
        try:
            from backend.services.whatsapp.src.events import (
                start_appointment_status_consumer,
                stop_appointment_status_consumer as _stop_appointment_status_consumer,
            )

            start_appointment_status_consumer()
            stop_appointment_status_consumer = _stop_appointment_status_consumer
            logger.info("[OK] WhatsApp appointment status consumer started")
        except Exception as exc:
            logger.error("[ERROR] WhatsApp appointment status consumer failed: %s", exc)

    yield
    logger.info("[END] Shutting down WhatsApp Service...")
    if stop_appointment_status_consumer is not None:
        try:
            await stop_appointment_status_consumer()
        except Exception as exc:
            logger.error("[ERROR] Appointment consumer shutdown: %s", exc)
    try:
        await cleanup_database(wait_for_connections=True, timeout=30.0)
    except Exception as exc:
        logger.error("[ERROR] Cleanup: %s", exc)


app = FastAPI(
    title="WhatsApp Service",
    description="WhatsApp messaging microservice",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
    redirect_slashes=False,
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
    return {"status": "healthy", "service": "whatsapp"}


if __name__ == "__main__":
    import os
    import uvicorn

    cfg = get_config()
    uvicorn.run(
        "main:app",
        host=cfg.microservice.service_host,
        port=int(os.getenv("PORT", "8080")),
        reload=cfg.is_development(),
        log_level=cfg.observability.log_level.lower(),
    )

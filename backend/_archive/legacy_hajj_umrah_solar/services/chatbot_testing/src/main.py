"""Chatbot testing microservice entrypoint."""

import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

_app_root = Path(__file__).resolve().parents[4]
if str(_app_root) not in sys.path:
    sys.path.insert(0, str(_app_root))

from backend.libs.common.config import get_config
from backend.libs.common.logging import get_logger, setup_logging
from backend.libs.db.connection import cleanup_database, initialize_database
from backend.services.chatbot_testing.src.api.routers import router
from backend.services.chatbot_testing.src.base.exceptions import ChatbotTestingError

setup_logging("chatbot_testing_service")
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Open the shared database pool for the process lifetime."""
    logger.info("[START] Starting Chatbot Testing Service...")
    try:
        await initialize_database()
        logger.info("[OK] Database connection initialized")
        yield
    finally:
        logger.info("[END] Shutting down Chatbot Testing Service...")
        try:
            await cleanup_database(wait_for_connections=True, timeout=30.0)
        except Exception as exc:
            logger.error("[ERROR] Cleanup: %s", exc)


app = FastAPI(
    title="Chatbot Testing Service",
    description="Dashboard harness for the Umrah chatbot",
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


@app.exception_handler(ChatbotTestingError)
async def chatbot_testing_exception_handler(
    request: Request, exc: ChatbotTestingError
) -> JSONResponse:
    """Map testing-domain errors to HTTP responses."""
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


app.include_router(router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Report process liveness."""
    return {"status": "healthy", "service": "chatbot_testing"}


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

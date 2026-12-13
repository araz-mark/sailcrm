"""Chatbot microservice entrypoint."""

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
from backend.services.chatbot.src.api.routers import router
from backend.services.chatbot.src.base.exceptions import (
    ChatbotError,
    ConversationNotFoundError,
    ExtractionError,
    LlmOutputError,
    TenantMismatchError,
    ToolExecutionError,
    ToolNotAllowedError,
    ValidationRejected,
)

setup_logging("chatbot_service")
logger = get_logger(__name__)

_STATUS_BY_TYPE: dict[type[ChatbotError], int] = {
    ConversationNotFoundError: 404,
    TenantMismatchError: 403,
    ExtractionError: 422,
    ValidationRejected: 422,
    ToolNotAllowedError: 403,
    ToolExecutionError: 502,
    LlmOutputError: 502,
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Open the shared database pool for the process lifetime."""
    logger.info("[START] Starting Chatbot Service...")
    try:
        await initialize_database()
        logger.info("[OK] Database connection initialized")
        yield
    finally:
        logger.info("[END] Shutting down Chatbot Service...")
        try:
            await cleanup_database(wait_for_connections=True, timeout=30.0)
        except Exception as exc:
            logger.error("[ERROR] Cleanup: %s", exc)


app = FastAPI(
    title="Chatbot Service",
    description="Umrah conversational qualification and sales engine",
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


@app.exception_handler(ChatbotError)
async def chatbot_exception_handler(
    request: Request, exc: ChatbotError
) -> JSONResponse:
    """Map chatbot domain exceptions to HTTP responses."""
    status_code = _STATUS_BY_TYPE.get(type(exc), 400)
    logger.warning(
        "chatbot.exception status=%s code=%s", status_code, exc.error_code.value
    )
    return JSONResponse(status_code=status_code, content=exc.to_dict())


app.include_router(router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Report process liveness."""
    return {"status": "healthy", "service": "chatbot"}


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

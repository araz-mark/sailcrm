"""Structured JSON logging for the SIAL Accountants API.

Every line is a JSON object so Railway/Docker log collectors can parse it
without regexes. A request context (request id, user id) is carried in
ContextVars and merged into each record as it is written.

There is no tenant context: the backend serves one company.
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Dict, Optional

request_id_var: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
user_id_var: ContextVar[Optional[str]] = ContextVar("user_id", default=None)

# Attributes every LogRecord already carries; anything else on the record is
# treated as structured context and copied into the JSON payload.
_RESERVED_RECORD_KEYS = frozenset(
    vars(logging.LogRecord("", 0, "", 0, "", None, None)).keys()
) | {"message", "asctime", "extra_fields"}


class JsonFormatter(logging.Formatter):
    """Render a log record as a single JSON line."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        request_id = request_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        user_id = user_id_var.get()
        if user_id:
            payload["user_id"] = user_id

        extra = getattr(record, "extra_fields", None) or {
            key: value
            for key, value in vars(record).items()
            if key not in _RESERVED_RECORD_KEYS and not key.startswith("_")
        }
        payload.update(extra)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def setup_logging(service_name: Optional[str] = None, level: str = "INFO") -> None:
    """Install the JSON formatter on the root logger (idempotent)."""
    root = logging.getLogger()
    root.setLevel(level)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.handlers = [handler]

    for noisy in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    logging.getLogger(__name__).info(
        "Logging configured", extra={"extra_fields": {"service": service_name or "backend"}}
    )


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger."""
    return logging.getLogger(name)


def setup_request_logging(request_id: str, user_id: Optional[str] = None) -> None:
    """Bind the request context for the current task."""
    request_id_var.set(request_id)
    user_id_var.set(user_id)


def clear_request_logging() -> None:
    """Drop the request context once the request finishes."""
    request_id_var.set(None)
    user_id_var.set(None)

"""Local development entry point for the API gateway.

``uvicorn backend.api_gateway.src.main:app`` creates the event loop *before*
importing the app, so the selector policy psycopg's async connections need is
applied too late on Windows ("Psycopg cannot use the 'ProactorEventLoop'").
The policy is set here, at import time, so both the parent process and a
``--reload`` child get it. Linux containers are unaffected.

    python backend/api_gateway/run.py
"""

import asyncio
import sys

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import uvicorn

from backend.libs.common.config import get_config


def main() -> None:
    """Run the gateway on the configured host and port."""
    config = get_config()
    uvicorn.run(
        "backend.api_gateway.src.main:app",
        host=config.microservice.service_host,
        port=config.microservice.service_port,
        reload=config.is_development(),
        log_level=config.observability.log_level.lower(),
    )


if __name__ == "__main__":
    main()

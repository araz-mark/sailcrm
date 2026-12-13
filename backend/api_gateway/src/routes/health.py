"""Health routes for the API gateway.

Liveness only: the process is healthy once uvicorn is listening. Database
reachability is reported separately by ``/api/v1/pool-stats`` so a slow or
paused Postgres never fails the Railway / load-balancer probe.
"""

from fastapi import APIRouter

router = APIRouter(tags=["Health"])

PROBE_PATHS = ("/health", "/health/")


@router.get("/health", summary="Liveness probe")
async def health_check() -> dict[str, str]:
    """Report that the API process is up and serving requests."""
    return {
        "status": "healthy",
        "version": "1.0.0",
    }

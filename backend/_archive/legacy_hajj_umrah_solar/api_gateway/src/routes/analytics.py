"""Analytics API routes mounted on the API gateway."""

from backend.services.analytics.src.api.routers import router

__all__ = ["router"]

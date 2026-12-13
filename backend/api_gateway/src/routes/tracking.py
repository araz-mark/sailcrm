"""Public website tracking and consent mounted on the API gateway."""

from backend.services.analytics.src.api.routers import public_router as router

__all__ = ["router"]

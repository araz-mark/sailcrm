"""Facebook API routes mounted on the API gateway."""

from backend.services.facebook.api.routers import router

__all__ = ["router"]

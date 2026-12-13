"""Staff booking reads mounted on the API gateway."""

from backend.services.booking.src.api.routers import router

__all__ = ["router"]

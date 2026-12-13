"""Public booking wizard mounted on the API gateway."""

from backend.services.booking.src.api.public_routers import public_router as router

__all__ = ["router"]

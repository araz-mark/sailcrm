"""Public lead intake mounted on the API gateway."""

from backend.services.forms.src.api.public_routers import public_router as router

__all__ = ["router"]

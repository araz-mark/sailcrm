"""Users routes mounted on the API gateway."""

from backend.services.users.src.api.routers import router

__all__ = ["router"]

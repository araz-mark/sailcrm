"""Branch routes mounted on the API gateway."""

from backend.services.branches.src.api.routers import router

__all__ = ["router"]

"""Channels routes mounted on the API gateway."""

from backend.services.channels.src.api.routers import router

__all__ = ["router"]

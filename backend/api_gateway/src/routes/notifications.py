"""Notification bell routes mounted on the API gateway."""

from backend.services.notifications.src.api.routers import router

__all__ = ["router"]

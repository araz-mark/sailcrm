"""Inbox API routes mounted on the API gateway."""

from backend.services.inbox.src.api.routers import router

__all__ = ["router"]

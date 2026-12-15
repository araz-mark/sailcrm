"""Calendly webhook receiver mounted on the API gateway."""

from backend.services.booking.src.api.webhook_routers import webhook_router as router

__all__ = ["router"]

"""WhatsApp API routes mounted on the API gateway."""

from backend.services.whatsapp.src.api.routers import router

__all__ = ["router"]

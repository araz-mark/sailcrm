"""
Products API Gateway routes — authenticated tenant product catalogue.

The service owns the whole router (prefix ``/api/v1/products``); the gateway
only re-exports it so the routes are mounted in-process.
"""

from backend.services.products.src.api.routers import router as products_router

router = products_router

"""
Settings API Gateway routes — authenticated tenant company settings and currency.
"""

# The service's aggregate router: the company profile (admin-only) plus the
# display currency read that every tenant role needs for price formatting.
from backend.services.settings.src.api.routers import router

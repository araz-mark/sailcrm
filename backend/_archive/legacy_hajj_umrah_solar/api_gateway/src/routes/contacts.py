"""
Contacts API Gateway routes — authenticated tenant leads and their quotes.
"""

# The service's aggregate router: list, create, detail, replace and soft delete,
# all under /api/v1/contacts.
from backend.services.contacts.src.api.routers import router

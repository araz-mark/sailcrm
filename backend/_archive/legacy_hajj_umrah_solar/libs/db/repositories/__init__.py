"""Database repositories and shared persistence helpers.

Import concrete repositories from their modules directly, e.g.
``backend.libs.db.repositories.structured_knowledge_repository``.
Avoid eager imports here so lightweight services (api-gateway)
do not load chatbot-only Module 6 dependencies at startup.
"""

__all__: list[str] = []

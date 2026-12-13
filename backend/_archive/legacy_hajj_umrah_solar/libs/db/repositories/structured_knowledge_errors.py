"""Shared exceptions for structured knowledge catalog persistence."""


class StructuredKnowledgeNotFoundError(LookupError):
    """Raised when a tenant-scoped catalog row does not exist."""


class StructuredKnowledgeConflictError(ValueError):
    """Raised on unique or referential integrity violations."""

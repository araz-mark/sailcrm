"""Domain errors for Module 10 governance repositories and services."""


class GovernanceNotFoundError(LookupError):
    """Raised when a tenant-scoped governance row does not exist."""


class GovernanceConflictError(ValueError):
    """Raised when a governance write violates uniqueness or lifecycle constraints."""


class GovernanceValidationError(ValueError):
    """Raised when membership or lifecycle validation fails before persistence."""

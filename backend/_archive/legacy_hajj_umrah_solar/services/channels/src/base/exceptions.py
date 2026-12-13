"""Domain exceptions for the channels service."""

from __future__ import annotations


class ChannelException(Exception):
    """Base exception for channel module errors."""

    default_message: str = "A channel error occurred"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.default_message)


class ChannelNotFoundException(ChannelException):
    """Raised when a channel thread does not exist."""

    default_message = "Channel not found"


class LeadNotFoundException(ChannelException):
    """Raised when the lead for a channel does not exist."""

    default_message = "Lead not found"


class PackageOptionNotFoundException(ChannelException):
    """Raised when a package option context is invalid."""

    default_message = "Package option not found"


class WorkspaceNotFoundException(ChannelException):
    """Raised when a workspace context is invalid."""

    default_message = "Workspace not found"


class ValidationException(ChannelException):
    """Raised when input fails business validation."""

    default_message = "Validation failed"

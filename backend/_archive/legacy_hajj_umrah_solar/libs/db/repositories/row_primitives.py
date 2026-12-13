"""Shared row coercion helpers for raw psycopg3 query results.

Pure conversion utilities with no database access and no domain imports.
Used by repository row mappers in service layers.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Mapping, Optional, TypeVar, Union
from uuid import UUID

EnumT = TypeVar("EnumT", bound=Enum)


def coerce_row(row: Any) -> Mapping[str, Any]:
    """Normalize a psycopg dict row or mapping into a read-only mapping view."""
    if isinstance(row, Mapping):
        return row
    if hasattr(row, "_asdict"):
        return row._asdict()
    return dict(row)


def uuid_to_str(value: Any, *, field_name: str = "id") -> str:
    """Convert a database UUID value to the normalized string ID used in domain models."""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            raise ValueError(f"{field_name} must not be empty or whitespace-only.")
        return normalized
    raise TypeError(
        f"{field_name} must be a UUID or string identifier, got {type(value)!r}."
    )


def optional_uuid_to_str(value: Any, *, field_name: str = "id") -> Optional[str]:
    """Convert an optional database UUID to a normalized string ID."""
    if value is None:
        return None
    return uuid_to_str(value, field_name=field_name)


def str_to_uuid(value: str, *, field_name: str = "id") -> UUID:
    """Convert a domain string identifier to UUID for database parameters."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must not be empty or whitespace-only.")
    return UUID(value.strip())


def optional_str_to_uuid(value: Optional[str], *, field_name: str = "id") -> Optional[UUID]:
    """Convert an optional domain string identifier to UUID."""
    if value is None:
        return None
    return str_to_uuid(value, field_name=field_name)


def require_tenant_id(value: Any) -> str:
    """Preserve tenant_id as a non-blank string."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError("tenant_id must not be empty or whitespace-only.")
    return value


def parse_enum(value: Any, enum_type: type[EnumT], *, field_name: str) -> EnumT:
    """Convert a PostgreSQL enum or string value into a domain enum member."""
    if isinstance(value, enum_type):
        return value
    if isinstance(value, str):
        try:
            return enum_type(value)
        except ValueError as exc:
            raise ValueError(
                f"{field_name} value {value!r} is not a valid {enum_type.__name__}."
            ) from exc
    raise TypeError(
        f"{field_name} must be {enum_type.__name__} or str, got {type(value)!r}."
    )


def parse_jsonb_string_array(value: Any, *, field_name: str) -> tuple[str, ...]:
    """Convert a JSONB string array column into an immutable string tuple."""
    if value is None:
        return ()
    if isinstance(value, tuple):
        return tuple(str(item) for item in value)
    if isinstance(value, list):
        return tuple(str(item) for item in value)
    raise TypeError(
        f"{field_name} must be a JSONB array, got {type(value)!r}."
    )


def require_datetime(value: Any, *, field_name: str) -> datetime:
    """Preserve timestamptz values returned by psycopg without altering timezone."""
    if not isinstance(value, datetime):
        raise TypeError(
            f"{field_name} must be a datetime, got {type(value)!r}."
        )
    return value


def optional_datetime(value: Any, *, field_name: str) -> Optional[datetime]:
    """Preserve an optional timestamptz value returned by psycopg."""
    if value is None:
        return None
    return require_datetime(value, field_name=field_name)


def optional_str(value: Any) -> Optional[str]:
    """Normalize optional text columns."""
    if value is None:
        return None
    text = str(value)
    return text if text else None

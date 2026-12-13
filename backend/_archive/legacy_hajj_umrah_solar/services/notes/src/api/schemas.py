"""Pydantic I/O models for the notes service.

The browser speaks camelCase; ``frontend/src/lib/api/transform.ts`` rewrites the
keys on the way in and out, so everything here is snake_case and matches the
columns in ``d9e0f1a2b3c4_add_contact_notes``.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.services.notes.src.domain.constants import (
    BODY_MAX_LENGTH,
    DEFAULT_NOTE_COLOR,
    TITLE_MAX_LENGTH,
)

# Kept as a Literal so an unknown swatch is rejected at the route boundary; the
# table CHECKs the same list.
NoteColor = Literal[
    "yellow",
    "green",
    "blue",
    "grey",
    "teal",
    "pink",
    "orange",
    "red",
    "purple",
    "cyan",
]


class NoteWrite(BaseModel):
    """The fields the composer sends."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: Optional[str] = Field(
        None,
        max_length=TITLE_MAX_LENGTH,
        description="Optional heading; blank becomes null",
    )
    body: str = Field(..., min_length=1, max_length=BODY_MAX_LENGTH, description="Note text")
    color: NoteColor = Field(DEFAULT_NOTE_COLOR, description="Card highlight key")
    pinned: bool = Field(False, description="Pinned notes sort above the rest")

    @field_validator("title")
    @classmethod
    def _blank_title_to_none(cls, value: Optional[str]) -> Optional[str]:
        """The column is CHECKed against blank text, so '' becomes NULL."""
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("body")
    @classmethod
    def _strip_body(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("body cannot be empty")
        return stripped


class CreateNoteRequest(NoteWrite):
    """Request body for creating an internal contact note."""

    contact_id: UUID = Field(..., description="Contact this note belongs to")


class UpdateNoteRequest(BaseModel):
    """Request body for updating a note.

    Every field is optional and only the keys that were sent are written, so the
    list can flip ``pinned`` without re-sending the body, while the composer sends
    the whole note. ``title: null`` clears the heading.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    title: Optional[str] = Field(None, max_length=TITLE_MAX_LENGTH)
    body: Optional[str] = Field(None, min_length=1, max_length=BODY_MAX_LENGTH)
    color: Optional[NoteColor] = Field(None, description="Card highlight key")
    pinned: Optional[bool] = Field(None, description="Pinned notes sort above the rest")

    @field_validator("title")
    @classmethod
    def _blank_title_to_none(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("body")
    @classmethod
    def _strip_body(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("body cannot be empty")
        return stripped

    @model_validator(mode="after")
    def _reject_null_for_not_null_columns(self) -> "UpdateNoteRequest":
        """`title: null` clears the heading, but the other columns are NOT NULL.

        Without this an explicit ``"body": null`` reaches the UPDATE and the row
        constraint turns a bad request into a 500.
        """
        for field in ("body", "color", "pinned"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null; omit it to keep the stored value")
        return self


class NoteResponse(BaseModel):
    """A note as the drawer renders it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(..., description="Note UUID")
    tenant_id: str = Field(..., description="Tenant identifier")
    contact_id: UUID = Field(..., description="Linked contact UUID")
    title: Optional[str] = Field(None, description="Optional heading")
    body: str = Field(..., description="Note text")
    color: NoteColor = Field(..., description="Card highlight key")
    pinned: bool = Field(..., description="Sorts above unpinned notes")
    created_by: Optional[UUID] = Field(None, description="Author user id")
    created_by_name: Optional[str] = Field(
        None,
        description="Author display name (falls back to email when name is empty)",
    )
    updated_by: Optional[UUID] = Field(None, description="Last editor user id")
    created_at: datetime = Field(..., description="Created timestamp")
    updated_at: datetime = Field(..., description="Updated timestamp")


class ListNotesResponse(BaseModel):
    """Pinned first, then newest first."""

    notes: List[NoteResponse] = Field(default_factory=list)
    total: int = Field(..., ge=0, description="Total notes for the contact")
    page: int = Field(..., ge=1, description="Current page (1-based)")
    page_size: int = Field(..., ge=1, description="Page size")

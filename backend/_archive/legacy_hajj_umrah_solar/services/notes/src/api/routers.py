"""HTTP routes for internal contact notes.

Public surface (all under ``/api/v1/notes``)::

    POST   ""              create a note against a contact
    GET    ""              list one contact's notes, pinned first
    GET    "/{note_id}"    one note
    PUT    "/{note_id}"    patch title, body, colour or the pin
    DELETE "/{note_id}"    delete a note

Handlers stay thin: resolve ``tenant_id`` / ``user_id`` from ``get_current_user``,
call ``NotesService`` and return a schema. No SQL, and no ``HTTPException`` for
domain cases - the typed exceptions bubble to the handler registered in
``main.py``.
"""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from backend.libs.auth.permissions import get_current_user, require_lead_collaborator
from backend.libs.common.exceptions import BusinessLogicException, ErrorCode
from backend.services.notes.src.api.schemas import (
    CreateNoteRequest,
    ListNotesResponse,
    NoteResponse,
    UpdateNoteRequest,
)
from backend.services.notes.src.domain.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from backend.services.notes.src.services.notes_service import get_notes_service

router = APIRouter(prefix="/api/v1/notes", tags=["Notes"], redirect_slashes=False)

# Working a lead is the job of every customer-facing role, so reads and writes
# share the same gate the contact drawer uses.
_NOTES_ACCESS = require_lead_collaborator()


@router.post(
    "",
    response_model=NoteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create contact note",
    description="Create an internal note linked to a CRM contact.",
)
async def create_note(
    request: CreateNoteRequest,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_NOTES_ACCESS),
) -> NoteResponse:
    """Create a tenant-scoped internal note."""
    return await get_notes_service().create_note(
        tenant_id=current_user["tenant_id"],
        request=request,
        created_by=UUID(current_user["user_id"]),
    )


@router.get(
    "",
    response_model=ListNotesResponse,
    summary="List contact notes",
    description="List one contact's internal notes: pinned first, then newest first.",
)
async def list_notes(
    contact_id: UUID = Query(..., description="Contact to list notes for"),
    page: int = Query(1, ge=1),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_NOTES_ACCESS),
) -> ListNotesResponse:
    """List notes for a contact."""
    return await get_notes_service().list_notes(
        tenant_id=current_user["tenant_id"],
        contact_id=contact_id,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{note_id}",
    response_model=NoteResponse,
    summary="Get contact note",
    description="Fetch one internal note by id.",
)
async def get_note(
    note_id: UUID,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_NOTES_ACCESS),
) -> NoteResponse:
    """Fetch a single note."""
    note: Optional[NoteResponse] = await get_notes_service().get_note(
        tenant_id=current_user["tenant_id"],
        note_id=note_id,
    )
    if note is None:
        raise BusinessLogicException(
            f"Note {note_id} not found",
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
        )
    return note


@router.put(
    "/{note_id}",
    response_model=NoteResponse,
    summary="Update contact note",
    description=(
        "Patch the keys that were sent. The list sends only `pinned` when it flips "
        "the pin; the composer sends title, body and colour together."
    ),
)
async def update_note(
    note_id: UUID,
    request: UpdateNoteRequest,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_NOTES_ACCESS),
) -> NoteResponse:
    """Update a note."""
    return await get_notes_service().update_note(
        tenant_id=current_user["tenant_id"],
        note_id=note_id,
        request=request,
        updated_by=UUID(current_user["user_id"]),
    )


@router.delete(
    "/{note_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete contact note",
    description="Delete an internal note.",
)
async def delete_note(
    note_id: UUID,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_NOTES_ACCESS),
) -> Response:
    """Delete a note."""
    await get_notes_service().delete_note(
        tenant_id=current_user["tenant_id"],
        note_id=note_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)

"""Business logic for the internal notes written against a contact.

The service owns the whole aggregate: one ``get_db_connection`` per call and one
explicit ``commit()`` on writes, exactly like ``contacts`` and ``products``. Every
statement filters on ``tenant_id`` as well, because the connection role carries
BYPASSRLS (see ``libs/db``) and the policy alone would not be enforced.

The author line is resolved from ``users`` on read instead of being copied into
the row, so a renamed team member shows up under their current name on the notes
they wrote months ago.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID, uuid4

from backend.libs.common.exceptions import (
    BusinessLogicException,
    DatabaseException,
    ErrorCode,
)
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.notes.src.api.schemas import (
    CreateNoteRequest,
    ListNotesResponse,
    NoteResponse,
    UpdateNoteRequest,
)
from backend.services.notes.src.domain.models import ContactNoteRecord

logger = get_logger(__name__)

_NOTES_TABLE = "contact_notes"


def _row_to_record(row: dict) -> ContactNoteRecord:
    """Map a joined row onto the domain record, resolving the author line."""
    name = row.get("created_by_name")
    email = row.get("created_by_email")
    author: Optional[str] = None
    if isinstance(name, str) and name.strip() != "":
        author = name.strip()
    elif isinstance(email, str) and email.strip() != "":
        author = email.strip()

    return ContactNoteRecord(
        id=row["id"],
        tenant_id=row["tenant_id"],
        contact_id=row["contact_id"],
        body=row["body"],
        color=row["color"],
        pinned=bool(row["pinned"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        title=row.get("title"),
        created_by=row.get("created_by"),
        created_by_name=author,
        updated_by=row.get("updated_by"),
    )


def _row_to_response(row: dict) -> NoteResponse:
    """SQL row -> domain record -> wire schema."""
    return NoteResponse.model_validate(_row_to_record(row))


class NotesService:
    """CRUD operations for tenant-scoped internal contact notes."""

    _SELECT = """
        SELECT
            n.id,
            n.tenant_id,
            n.contact_id,
            n.title,
            n.body,
            n.color,
            n.pinned,
            n.created_by,
            n.updated_by,
            n.created_at,
            n.updated_at,
            NULLIF(BTRIM(COALESCE(u.name, '')), '') AS created_by_name,
            u.email AS created_by_email
        FROM contact_notes n
        LEFT JOIN users u
            ON u.id = n.created_by
           AND u.tenant_id = n.tenant_id
    """

    async def _validate_contact(self, cur, tenant_id: str, contact_id: UUID) -> None:
        """A note may only hang off a live contact of the same tenant."""
        await cur.execute(
            """
            SELECT id FROM contacts
            WHERE id = %s AND tenant_id = %s AND deleted_at IS NULL
            LIMIT 1
            """,
            (contact_id, tenant_id),
        )
        if not await cur.fetchone():
            raise BusinessLogicException(
                f"Contact {contact_id} not found",
                error_code=ErrorCode.RESOURCE_NOT_FOUND,
            )

    async def _fetch_note_row(self, cur, tenant_id: str, note_id: UUID) -> Optional[dict]:
        await cur.execute(
            f"""
            {self._SELECT}
            WHERE n.tenant_id = %s AND n.id = %s
            LIMIT 1
            """,
            (tenant_id, note_id),
        )
        return await cur.fetchone()

    async def create_note(
        self,
        tenant_id: str,
        request: CreateNoteRequest,
        *,
        created_by: Optional[UUID] = None,
    ) -> NoteResponse:
        """Create a note against a contact."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await self._validate_contact(cur, tenant_id, request.contact_id)

                    note_id = uuid4()
                    now = datetime.now(timezone.utc)

                    await cur.execute(
                        """
                        INSERT INTO contact_notes (
                            id, tenant_id, contact_id, title, body, color, pinned,
                            created_by, updated_by, created_at, updated_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            note_id,
                            tenant_id,
                            request.contact_id,
                            request.title,
                            request.body,
                            request.color,
                            request.pinned,
                            created_by,
                            created_by,
                            now,
                            now,
                        ),
                    )
                    if not await cur.fetchone():
                        raise DatabaseException("Failed to create note")
                    await conn.commit()

                    row = await self._fetch_note_row(cur, tenant_id, note_id)
                    if not row:
                        raise DatabaseException("Failed to load the created note")
                    return _row_to_response(row)
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Error creating note: %s", exc, exc_info=True)
            raise DatabaseException(f"Failed to create note: {exc}") from exc

    async def list_notes(
        self,
        tenant_id: str,
        *,
        contact_id: UUID,
        page: int = 1,
        page_size: int = 50,
    ) -> ListNotesResponse:
        """List one contact's notes: pinned first, then newest first."""
        offset = (page - 1) * page_size
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await self._validate_contact(cur, tenant_id, contact_id)

                    await cur.execute(
                        """
                        SELECT COUNT(*) AS total
                        FROM contact_notes
                        WHERE tenant_id = %s AND contact_id = %s
                        """,
                        (tenant_id, contact_id),
                    )
                    count_row = await cur.fetchone()
                    total = int(count_row["total"]) if count_row else 0

                    await cur.execute(
                        f"""
                        {self._SELECT}
                        WHERE n.tenant_id = %s AND n.contact_id = %s
                        ORDER BY n.pinned DESC, n.created_at DESC
                        LIMIT %s OFFSET %s
                        """,
                        (tenant_id, contact_id, page_size, offset),
                    )
                    rows = await cur.fetchall()

            return ListNotesResponse(
                notes=[_row_to_response(row) for row in rows],
                total=total,
                page=page,
                page_size=page_size,
            )
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Error listing notes: %s", exc, exc_info=True)
            raise DatabaseException(f"Failed to list notes: {exc}") from exc

    async def get_note(self, tenant_id: str, note_id: UUID) -> Optional[NoteResponse]:
        """Fetch one note by id, or ``None`` when it is not the tenant's."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    row = await self._fetch_note_row(cur, tenant_id, note_id)
                    return _row_to_response(row) if row else None
        except Exception as exc:
            logger.error("Error fetching note %s: %s", note_id, exc, exc_info=True)
            raise DatabaseException(f"Failed to fetch note: {exc}") from exc

    async def update_note(
        self,
        tenant_id: str,
        note_id: UUID,
        request: UpdateNoteRequest,
        *,
        updated_by: Optional[UUID] = None,
    ) -> NoteResponse:
        """Patch the keys that were sent; a partial save keeps the rest.

        The list only sends ``pinned`` when it toggles the pin, while the composer
        sends title, body and colour together - hence the field-by-field SET
        clause instead of a full replace.
        """
        assignments: list[str] = []
        values: list[Any] = []

        sent = request.model_fields_set
        if "title" in sent:
            assignments.append("title = %s")
            values.append(request.title)
        if "body" in sent:
            assignments.append("body = %s")
            values.append(request.body)
        if "color" in sent:
            assignments.append("color = %s")
            values.append(request.color)
        if "pinned" in sent:
            assignments.append("pinned = %s")
            values.append(request.pinned)

        if not assignments:
            raise BusinessLogicException(
                "Nothing to update",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        assignments.extend(["updated_by = %s", "updated_at = %s"])
        values.extend([updated_by, datetime.now(timezone.utc)])
        values.extend([tenant_id, note_id])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        UPDATE contact_notes
                        SET {", ".join(assignments)}
                        WHERE tenant_id = %s AND id = %s
                        RETURNING id
                        """,
                        tuple(values),
                    )
                    if not await cur.fetchone():
                        raise BusinessLogicException(
                            f"Note {note_id} not found",
                            error_code=ErrorCode.RESOURCE_NOT_FOUND,
                        )
                    await conn.commit()

                    row = await self._fetch_note_row(cur, tenant_id, note_id)
                    if not row:
                        raise BusinessLogicException(
                            f"Note {note_id} not found",
                            error_code=ErrorCode.RESOURCE_NOT_FOUND,
                        )
                    return _row_to_response(row)
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Error updating note %s: %s", note_id, exc, exc_info=True)
            raise DatabaseException(f"Failed to update note: {exc}") from exc

    async def delete_note(self, tenant_id: str, note_id: UUID) -> UUID:
        """Hard delete: an internal note has no downstream history to preserve."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        DELETE FROM contact_notes
                        WHERE tenant_id = %s AND id = %s
                        RETURNING id
                        """,
                        (tenant_id, note_id),
                    )
                    row = await cur.fetchone()
                    if not row:
                        raise BusinessLogicException(
                            f"Note {note_id} not found",
                            error_code=ErrorCode.RESOURCE_NOT_FOUND,
                        )
                    await conn.commit()
                    return row["id"]
        except BusinessLogicException:
            raise
        except Exception as exc:
            logger.error("Error deleting note %s: %s", note_id, exc, exc_info=True)
            raise DatabaseException(f"Failed to delete note: {exc}") from exc


_notes_service: Optional[NotesService] = None


def get_notes_service() -> NotesService:
    """Return the notes service singleton."""
    global _notes_service
    if _notes_service is None:
        _notes_service = NotesService()
    return _notes_service

"""Lead sources — where the company's enquiries come from.

A source is staff-managed data, not an enum: the list is an answer only the
company can give ("Google Ads", "Facebook ads", "SEO website", "Referral", …),
so the table starts empty and the Settings tab owns it. This service is the one
place that knows how a source is named, ordered and retired, and what a lead is
allowed to point at.

Writes commit here; routers stay thin. Raw psycopg like the other services in
this repo: the ORM classes under ``libs/contracts/models`` exist so Alembic can
see the tables, not as a query layer.
"""

from typing import Any, Dict, List, Optional, Sequence

from psycopg import errors as psycopg_errors

from backend.libs.common.exceptions import (
    BusinessLogicException,
    ErrorCode,
    ValidationException,
)
from backend.libs.common.logging import get_logger
from backend.libs.contracts.models.lead import (
    SOURCE_PUBLIC_COLUMNS,
    serialize_source,
)
from backend.libs.db.connection import get_db_connection
from backend.services.forms.src.domain.slugs import slugify_label

logger = get_logger(__name__)

_NAME_MAX_LEN = 80
# ``leads.source`` is VARCHAR(60); a slug longer than that cannot be stored.
_SLUG_MAX_LEN = 60


def slugify_source_name(name: str) -> str:
    """Derive the immutable slug stored on every lead from a source's name."""
    return slugify_label(name, max_length=_SLUG_MAX_LEN)


def _clean_name(name: Optional[str]) -> str:
    """Collapse whitespace so "Google  Ads" and "Google Ads" are one source."""
    cleaned = " ".join((name or "").split())
    if not cleaned:
        raise ValidationException("Source name must not be blank", field="name")
    if len(cleaned) > _NAME_MAX_LEN:
        raise ValidationException(
            f"Source name may be at most {_NAME_MAX_LEN} characters",
            error_code=ErrorCode.INVALID_VALUE,
            field="name",
        )
    return cleaned


class SourceService:
    """CRUD for the source catalogue, kept in display order."""

    async def list_sources(self) -> Dict[str, Any]:
        """Return every source in display order, inactive ones included.

        The list is a handful of rows, so it is never paginated: the lead form
        needs the whole catalogue to offer a complete dropdown, and the Settings
        tab needs the retired rows too (leads already filed under them still
        resolve to a name).
        """
        async with get_db_connection(autocommit=True) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {SOURCE_PUBLIC_COLUMNS} FROM lead_sources ORDER BY position, id"
                )
                rows = await cur.fetchall()

        return {"items": [serialize_source(row) for row in rows]}

    async def get_source(self, source_id: str) -> Dict[str, Any]:
        """Return one source."""
        async with get_db_connection(autocommit=True) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {SOURCE_PUBLIC_COLUMNS} FROM lead_sources WHERE id = %s",
                    (source_id,),
                )
                row = await cur.fetchone()

        if not row:
            raise BusinessLogicException(
                "Source not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
            )
        return serialize_source(row)

    async def create_source(
        self, *, name: str, position: Optional[int] = None
    ) -> Dict[str, Any]:
        """Add a source, appended to the end of the list when no order is given."""
        cleaned = _clean_name(name)
        slug = slugify_source_name(cleaned)
        if not slug:
            raise ValidationException(
                "Source name must contain letters or digits",
                error_code=ErrorCode.INVALID_FORMAT,
                field="name",
            )

        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT 1 FROM lead_sources WHERE slug = %s OR lower(name) = lower(%s)",
                        (slug, cleaned),
                    )
                    if await cur.fetchone():
                        raise BusinessLogicException(
                            "A source with that name already exists",
                            error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
                        )

                    await cur.execute(
                        """
                        INSERT INTO lead_sources (slug, name, position)
                        VALUES (
                            %s, %s,
                            COALESCE(%s, (SELECT COALESCE(MAX(position) + 1, 0) FROM lead_sources))
                        )
                        RETURNING id
                        """,
                        (slug, cleaned, position),
                    )
                    created = await cur.fetchone()
                    await self._renumber_positions(cur)
                    await cur.execute(
                        f"SELECT {SOURCE_PUBLIC_COLUMNS} FROM lead_sources WHERE id = %s",
                        (created["id"],),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except psycopg_errors.UniqueViolation:
            raise BusinessLogicException(
                "A source with that name already exists",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            )

        logger.info("Lead source created: slug=%s position=%s", row["slug"], row["position"])
        return serialize_source(row)

    async def update_source(
        self,
        source_id: str,
        *,
        name: Optional[str] = None,
        position: Optional[int] = None,
        is_active: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Rename, reorder or (de)activate a source. The slug never changes."""
        fields: List[str] = []
        values: List[Any] = []

        if name is not None:
            cleaned = _clean_name(name)
            fields.append("name = %s")
            values.append(cleaned)
        if position is not None:
            fields.append("position = %s")
            values.append(position)
        if is_active is not None:
            fields.append("is_active = %s")
            values.append(is_active)

        if not fields:
            return await self.get_source(source_id)

        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT 1 FROM lead_sources WHERE id = %s", (source_id,)
                    )
                    if not await cur.fetchone():
                        raise BusinessLogicException(
                            "Source not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
                        )
                    if name is not None:
                        await cur.execute(
                            """
                            SELECT 1 FROM lead_sources
                            WHERE lower(name) = lower(%s) AND id <> %s
                            """,
                            (cleaned, source_id),
                        )
                        if await cur.fetchone():
                            raise BusinessLogicException(
                                "A source with that name already exists",
                                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
                            )

                    await cur.execute(
                        f"UPDATE lead_sources SET {', '.join(fields)} WHERE id = %s",
                        tuple(values) + (source_id,),
                    )
                    await self._renumber_positions(cur)
                    await cur.execute(
                        f"SELECT {SOURCE_PUBLIC_COLUMNS} FROM lead_sources WHERE id = %s",
                        (source_id,),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except psycopg_errors.UniqueViolation:
            raise BusinessLogicException(
                "A source with that name already exists",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            )

        logger.info("Lead source updated: id=%s fields=%s", source_id, ", ".join(fields))
        return serialize_source(row)

    async def delete_source(self, source_id: str) -> None:
        """Delete a source no lead points at.

        A source in use is refused rather than cascading leads to "unset" —
        re-attributing those leads is a staff decision, and the foreign key
        would block the delete anyway.
        """
        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT slug FROM lead_sources WHERE id = %s", (source_id,)
                    )
                    row = await cur.fetchone()
                    if not row:
                        raise BusinessLogicException(
                            "Source not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
                        )

                    await cur.execute(
                        "SELECT count(*) AS total FROM leads WHERE source = %s",
                        (row["slug"],),
                    )
                    in_use = int((await cur.fetchone())["total"])
                    if in_use:
                        raise BusinessLogicException(
                            f"{in_use} lead(s) still use this source; change them first",
                            error_code=ErrorCode.OPERATION_NOT_ALLOWED,
                        )

                    await cur.execute("DELETE FROM lead_sources WHERE id = %s", (source_id,))
                    await self._renumber_positions(cur)
                await conn.commit()
        except psycopg_errors.ForeignKeyViolation:
            raise BusinessLogicException(
                "Leads still use this source; change them first",
                error_code=ErrorCode.OPERATION_NOT_ALLOWED,
            )

        logger.info("Lead source deleted: id=%s slug=%s", source_id, row["slug"])

    async def reorder_sources(self, source_ids: Sequence[str]) -> Dict[str, Any]:
        """Rewrite every position from an explicit order.

        Reordering one row at a time cannot express "move this before its
        predecessor" without temporary collisions, so the Settings tab sends
        the whole list instead and this rewrites it in one transaction.
        """
        requested = list(dict.fromkeys(source_ids))

        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT id::text AS id FROM lead_sources")
                known = {row["id"] for row in await cur.fetchall()}

            if set(requested) != known:
                raise ValidationException(
                    "Send every source exactly once, in the order you want them",
                    error_code=ErrorCode.INVALID_VALUE,
                    field="ids",
                )

            async with conn.cursor() as cur:
                await cur.executemany(
                    "UPDATE lead_sources SET position = %s WHERE id = %s",
                    [(index, source_id) for index, source_id in enumerate(requested)],
                )
                await self._renumber_positions(cur)
            await conn.commit()

        logger.info("Lead sources reordered: %s", ", ".join(requested))
        return await self.list_sources()

    async def assert_usable(self, slug: str) -> None:
        """Refuse to file a lead under a source that is missing or retired."""
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT is_active FROM lead_sources WHERE slug = %s", (slug,)
                )
                row = await cur.fetchone()

        if not row:
            raise ValidationException(
                "Unknown source", error_code=ErrorCode.INVALID_VALUE, field="source"
            )
        if not row["is_active"]:
            raise ValidationException(
                "That source is no longer active",
                error_code=ErrorCode.INVALID_VALUE,
                field="source",
            )

    @staticmethod
    async def _renumber_positions(cur: Any) -> None:
        """Close gaps so the list always reads 0..n-1 without duplicates.

        Positions are user input, so two sources can briefly share one (or hold
        a gap after a delete). Re-deriving them from the current order keeps the
        display stable without a unique constraint that would make every
        reorder a multi-row swap.
        """
        await cur.execute(
            """
            WITH ordered AS (
                SELECT id,
                       row_number() OVER (ORDER BY position, created_at, id) - 1
                           AS new_position
                FROM lead_sources
            )
            UPDATE lead_sources AS s
            SET position = o.new_position
            FROM ordered AS o
            WHERE s.id = o.id AND s.position <> o.new_position
            """
        )


_source_service: Optional[SourceService] = None


def get_source_service() -> SourceService:
    """Return the process-wide source service."""
    global _source_service
    if _source_service is None:
        _source_service = SourceService()
    return _source_service

"""Lead pipeline stages — the ordered vocabulary a lead moves through.

Stages are staff-managed data, not an enum: the pipeline is whatever sequence
of steps the practice actually works ("New", "Email sent", "Meeting booked").
This service owns that vocabulary — reads for the pickers, writes for the
Settings tab — and is the one place that knows which stages the rest of the
system depends on.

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
    STAGE_PUBLIC_COLUMNS,
    serialize_stage,
)
from backend.libs.db.connection import get_db_connection
from backend.services.forms.src.domain.slugs import slugify_label

logger = get_logger(__name__)

_NAME_MAX_LEN = 80
# ``leads.stage`` is VARCHAR(60); a slug longer than that cannot be stored.
_SLUG_MAX_LEN = 60


def slugify_stage_name(name: str) -> str:
    """Derive the immutable slug stored on every lead from a stage's name."""
    return slugify_label(name, max_length=_SLUG_MAX_LEN)


def _clean_name(name: Optional[str]) -> str:
    """Collapse whitespace so "Email  sent" and "Email sent" are one stage."""
    cleaned = " ".join((name or "").split())
    if not cleaned:
        raise ValidationException("Stage name must not be blank", field="name")
    if len(cleaned) > _NAME_MAX_LEN:
        raise ValidationException(
            f"Stage name may be at most {_NAME_MAX_LEN} characters",
            error_code=ErrorCode.INVALID_VALUE,
            field="name",
        )
    return cleaned


class StageService:
    """CRUD for the pipeline stages, kept in display order."""

    async def list_stages(self) -> Dict[str, Any]:
        """Return every stage in pipeline order, inactive ones included.

        The list is a handful of rows, so it is never paginated: the lead form
        needs the whole pipeline to offer a complete dropdown, and the Settings
        tab needs the retired rows too (leads already filed under them still
        resolve to a name).
        """
        async with get_db_connection(autocommit=True) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {STAGE_PUBLIC_COLUMNS} FROM lead_stages ORDER BY position, id"
                )
                rows = await cur.fetchall()

        return {"items": [serialize_stage(row) for row in rows]}

    async def get_stage(self, stage_id: str) -> Dict[str, Any]:
        """Return one stage."""
        async with get_db_connection(autocommit=True) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {STAGE_PUBLIC_COLUMNS} FROM lead_stages WHERE id = %s",
                    (stage_id,),
                )
                row = await cur.fetchone()

        if not row:
            raise BusinessLogicException("Stage not found", error_code=ErrorCode.RESOURCE_NOT_FOUND)
        return serialize_stage(row)

    async def create_stage(
        self, *, name: str, position: Optional[int] = None
    ) -> Dict[str, Any]:
        """Add a stage, appended to the end of the pipeline when no order is given."""
        cleaned = _clean_name(name)
        slug = slugify_stage_name(cleaned)
        if not slug:
            raise ValidationException(
                "Stage name must contain letters or digits",
                error_code=ErrorCode.INVALID_FORMAT,
                field="name",
            )

        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT 1 FROM lead_stages WHERE slug = %s OR lower(name) = lower(%s)",
                        (slug, cleaned),
                    )
                    if await cur.fetchone():
                        raise BusinessLogicException(
                            "A stage with that name already exists",
                            error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
                        )

                    await cur.execute(
                        """
                        INSERT INTO lead_stages (slug, name, position)
                        VALUES (
                            %s, %s,
                            COALESCE(%s, (SELECT COALESCE(MAX(position) + 1, 0) FROM lead_stages))
                        )
                        RETURNING id
                        """,
                        (slug, cleaned, position),
                    )
                    created = await cur.fetchone()
                    await self._renumber_positions(cur)
                    await cur.execute(
                        f"SELECT {STAGE_PUBLIC_COLUMNS} FROM lead_stages WHERE id = %s",
                        (created["id"],),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except psycopg_errors.UniqueViolation:
            raise BusinessLogicException(
                "A stage with that name already exists",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            )

        logger.info("Lead stage created: slug=%s position=%s", row["slug"], row["position"])
        return serialize_stage(row)

    async def update_stage(
        self,
        stage_id: str,
        *,
        name: Optional[str] = None,
        position: Optional[int] = None,
        is_active: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Rename, reorder or (de)activate a stage. The slug never changes."""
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
            return await self.get_stage(stage_id)

        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT slug, is_active FROM lead_stages WHERE id = %s", (stage_id,)
                    )
                    existing = await cur.fetchone()
                    if not existing:
                        raise BusinessLogicException(
                            "Stage not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
                        )
                    # Any stage can be hidden — including the seeded ones — as
                    # long as the pipeline keeps one stage a lead can be filed
                    # under; hiding the last active stage would empty the
                    # pickers and leave intake nowhere to go.
                    if is_active is False and existing["is_active"]:
                        await self._assert_not_last_active(cur, stage_id)
                    if name is not None:
                        await cur.execute(
                            """
                            SELECT 1 FROM lead_stages
                            WHERE lower(name) = lower(%s) AND id <> %s
                            """,
                            (cleaned, stage_id),
                        )
                        if await cur.fetchone():
                            raise BusinessLogicException(
                                "A stage with that name already exists",
                                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
                            )

                    await cur.execute(
                        f"UPDATE lead_stages SET {', '.join(fields)} WHERE id = %s",
                        tuple(values) + (stage_id,),
                    )
                    await self._renumber_positions(cur)
                    await cur.execute(
                        f"SELECT {STAGE_PUBLIC_COLUMNS} FROM lead_stages WHERE id = %s",
                        (stage_id,),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except psycopg_errors.UniqueViolation:
            raise BusinessLogicException(
                "A stage with that name already exists",
                error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            )

        logger.info("Lead stage updated: id=%s fields=%s", stage_id, ", ".join(fields))
        return serialize_stage(row)

    async def delete_stage(self, stage_id: str) -> None:
        """Delete any stage that no lead sits in, seeded ones included.

        A stage in use is refused rather than cascading leads somewhere else —
        moving those leads is a staff decision. Deleting the last active stage
        is refused too: the website still has to file new enquiries somewhere.
        """
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT slug, is_active FROM lead_stages WHERE id = %s", (stage_id,)
                )
                row = await cur.fetchone()
                if not row:
                    raise BusinessLogicException(
                        "Stage not found", error_code=ErrorCode.RESOURCE_NOT_FOUND
                    )

                await cur.execute(
                    "SELECT count(*) AS total FROM leads WHERE stage = %s", (row["slug"],)
                )
                in_use = int((await cur.fetchone())["total"])
                if in_use:
                    raise BusinessLogicException(
                        f"{in_use} lead(s) still use this stage; move them first",
                        error_code=ErrorCode.OPERATION_NOT_ALLOWED,
                    )

                if row["is_active"]:
                    await self._assert_not_last_active(cur, stage_id)

                await cur.execute("DELETE FROM lead_stages WHERE id = %s", (stage_id,))
                await self._renumber_positions(cur)
            await conn.commit()

        logger.info("Lead stage deleted: id=%s slug=%s", stage_id, row["slug"])

    async def reorder_stages(self, stage_ids: Sequence[str]) -> Dict[str, Any]:
        """Rewrite every position from an explicit order.

        Reordering one row at a time cannot express "move this before its
        predecessor" without temporary collisions, so the Settings tab sends
        the whole pipeline instead and this rewrites it in one transaction.
        """
        requested = list(dict.fromkeys(stage_ids))

        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT id::text AS id FROM lead_stages")
                known = {row["id"] for row in await cur.fetchall()}

            if set(requested) != known:
                raise ValidationException(
                    "Send every stage exactly once, in the order you want them",
                    error_code=ErrorCode.INVALID_VALUE,
                    field="ids",
                )

            async with conn.cursor() as cur:
                await cur.executemany(
                    "UPDATE lead_stages SET position = %s WHERE id = %s",
                    [(index, stage_id) for index, stage_id in enumerate(requested)],
                )
                await self._renumber_positions(cur)
            await conn.commit()

        logger.info("Lead stages reordered: %s", ", ".join(requested))
        return await self.list_stages()

    async def resolve_stage(self, preferred_slug: str) -> str:
        """Return the slug a machine-filed lead should be stored under.

        Staff own the pipeline and may hide or delete the seeded stages, so
        intake names its preference — ``new`` for an enquiry, ``spam`` for a
        bot signal, ``meeting_booked`` for a confirmed appointment — and gets
        the first stage that can still take a lead. A stage whose *name* reads
        as the preferred slug wins next, because a row staff created by hand
        ("Meeting Booked") carries whatever slug slugifying produced. Hiding
        a stage only leaves the pickers; a hidden row still receives what the
        platform files into it. A deleted one falls back to the first active
        stage so the public form can never be broken by a rename.
        """
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                return await self.resolve_stage_with(cur, preferred_slug)

    async def resolve_stage_with(self, cur: Any, preferred_slug: str) -> str:
        """Resolve the stage on a caller's already-open cursor.

        Intake uses this inside its own transaction so naming the stage costs
        one query instead of a separate pooled connection and round trip.
        """
        await cur.execute(
            """
            SELECT slug FROM lead_stages
            ORDER BY (slug = %s) DESC,
                     (lower(name) = replace(%s, '_', ' ')) DESC,
                     is_active DESC, position, id
            LIMIT 1
            """,
            (preferred_slug, preferred_slug),
        )
        row = await cur.fetchone()

        if row is None:
            raise BusinessLogicException(
                "No lead stage is configured; add one under Settings → Stages",
                error_code=ErrorCode.OPERATION_NOT_ALLOWED,
            )
        return row["slug"]

    async def assert_usable(self, slug: str) -> None:
        """Refuse to file a lead under a stage that is missing or retired."""
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT is_active FROM lead_stages WHERE slug = %s", (slug,)
                )
                row = await cur.fetchone()

        if not row:
            raise ValidationException(
                "Unknown stage", error_code=ErrorCode.INVALID_VALUE, field="stage"
            )
        if not row["is_active"]:
            raise ValidationException(
                "That stage is no longer active",
                error_code=ErrorCode.INVALID_VALUE,
                field="stage",
            )

    @staticmethod
    async def _assert_not_last_active(cur: Any, stage_id: str) -> None:
        """Refuse to remove the only stage a new lead could be filed under."""
        await cur.execute(
            "SELECT count(*) AS total FROM lead_stages WHERE is_active AND id <> %s",
            (stage_id,),
        )
        if int((await cur.fetchone())["total"]) == 0:
            raise BusinessLogicException(
                "At least one active stage is required; activate another stage first",
                error_code=ErrorCode.OPERATION_NOT_ALLOWED,
            )

    @staticmethod
    async def _renumber_positions(cur: Any) -> None:
        """Close gaps so the pipeline always reads 0..n-1 without duplicates.

        Positions are user input, so two stages can briefly share one (or hold
        a gap after a delete). Re-deriving them from the current order keeps
        the display stable without a unique constraint that would make every
        reorder a multi-row swap.
        """
        await cur.execute(
            """
            WITH ordered AS (
                SELECT id,
                       row_number() OVER (ORDER BY position, created_at, id) - 1
                           AS new_position
                FROM lead_stages
            )
            UPDATE lead_stages AS s
            SET position = o.new_position
            FROM ordered AS o
            WHERE s.id = o.id AND s.position <> o.new_position
            """
        )


_stage_service: Optional[StageService] = None


def get_stage_service() -> StageService:
    """Return the process-wide stage service."""
    global _stage_service
    if _stage_service is None:
        _stage_service = StageService()
    return _stage_service

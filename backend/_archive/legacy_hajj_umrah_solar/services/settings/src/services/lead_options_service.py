"""Business logic for the tenant's lead vocabularies: sources and pipeline stages.

Both lists have the same shape — a tenant-owned, hideable, named collection that
the lead screens read as dropdown options — so one service owns them and the
statement helpers take their table/column names from module constants (never
from a request).

The service owns the transaction boundary the same way
``company_profile_service`` does: one ``get_db_connection`` per call and one
explicit ``commit()``; the pool wrapper rolls back when the block raises.

Neither list is a foreign key for stored leads: a lead keeps the name it was
captured with, so renaming or deleting an option here never rewrites a lead.
"""

from __future__ import annotations

from typing import Any, Mapping, NoReturn, Optional, Sequence
from uuid import UUID

from psycopg import AsyncCursor, errors as psycopg_errors

from backend.libs.common.exceptions import (
    BusinessLogicException,
    DatabaseException,
    ErrorCode,
    HUPlatformException,
    ValidationException,
)
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.settings.src.domain.models import (
    LeadPipelineStage,
    LeadPipelineStagePatch,
    LeadSource,
    LeadSourcePatch,
)

logger = get_logger(__name__)

# `_update_row` interpolates the column names of the patch, so only these tables
# and columns may ever reach it.
_SOURCES_TABLE = "lead_sources"
_SOURCE_COLUMNS = "id, name, is_active"
_SOURCE_ORDER = "lower(name)"

_STAGES_TABLE = "lead_pipeline_stages"
_STAGE_COLUMNS = "id, name, position, is_active, is_sale_stage"
_STAGE_ORDER = "position, lower(name)"


def _to_source(row: Mapping[str, Any]) -> LeadSource:
    """Map a ``lead_sources`` row onto its frozen domain object."""
    return LeadSource(id=row["id"], name=row["name"], is_active=row["is_active"])


def _to_stage(row: Mapping[str, Any]) -> LeadPipelineStage:
    """Map a ``lead_pipeline_stages`` row onto its frozen domain object."""
    return LeadPipelineStage(
        id=row["id"],
        name=row["name"],
        position=row["position"],
        is_active=row["is_active"],
        is_sale_stage=row["is_sale_stage"],
    )


def _clean_name(name: Optional[str]) -> str:
    """Collapse surrounding and repeated whitespace so names dedupe cleanly."""
    return " ".join((name or "").split())


def _blank_name(kind: str) -> ValidationException:
    return ValidationException(f"{kind} name must not be blank", field="name")


def _not_found(kind: str, option_id: UUID | str) -> BusinessLogicException:
    return BusinessLogicException(
        f"{kind} not found",
        error_code=ErrorCode.RESOURCE_NOT_FOUND,
        details={"id": str(option_id)},
    )


def _constraint_name(exc: Exception) -> Optional[str]:
    diag = getattr(exc, "diag", None)
    return getattr(diag, "constraint_name", None) if diag is not None else None


def _raise_db_error(exc: Exception, *, context: str, duplicate: str) -> NoReturn:
    """Translate a driver error into the exception type the API maps."""
    if isinstance(exc, psycopg_errors.UniqueViolation):
        raise BusinessLogicException(
            duplicate,
            error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            details={"field": "name"},
        ) from exc

    if isinstance(exc, psycopg_errors.CheckViolation):
        raise ValidationException(
            "One of the values is not allowed",
            details={"constraint": _constraint_name(exc)},
        ) from exc

    raise DatabaseException(f"{context} failed") from exc


class LeadOptionsService:
    """Read and write the lead sources and pipeline stages of one tenant."""

    async def list_sources(
        self,
        tenant_id: str,
        include_inactive: bool = False,
    ) -> tuple[LeadSource, ...]:
        """Return the tenant's lead sources, alphabetical and active-only by default."""
        rows = await self._list(
            _SOURCES_TABLE,
            _SOURCE_COLUMNS,
            _SOURCE_ORDER,
            tenant_id,
            include_inactive=include_inactive,
        )
        return tuple(_to_source(row) for row in rows)

    async def create_source(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        name: str,
    ) -> LeadSource:
        """Add one source to the tenant; a duplicate name is a conflict."""
        cleaned = _clean_name(name)
        if not cleaned:
            raise _blank_name("Lead source")

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        INSERT INTO {_SOURCES_TABLE} (tenant_id, name, created_by, updated_by)
                        VALUES (%s, %s, %s, %s)
                        RETURNING {_SOURCE_COLUMNS}
                        """,
                        (tenant_id, cleaned, actor_id, actor_id),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            _raise_db_error(
                exc,
                context="Creating the lead source",
                duplicate="This lead source is already in the list",
            )

        if row is None:
            raise DatabaseException("Creating the lead source returned no row")
        return _to_source(dict(row))

    async def update_source(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        source_id: UUID | str,
        patch: LeadSourcePatch,
    ) -> LeadSource:
        """Rename or hide one source; an empty patch leaves the row as it is."""
        values: dict[str, Any] = {}
        if patch.name is not None:
            cleaned = _clean_name(patch.name)
            if not cleaned:
                raise _blank_name("Lead source")
            values["name"] = cleaned
        if patch.is_active is not None:
            values["is_active"] = patch.is_active

        row = await self._update(
            _SOURCES_TABLE,
            _SOURCE_COLUMNS,
            tenant_id,
            source_id,
            values,
            actor_id,
            context="Updating the lead source",
            duplicate="This lead source is already in the list",
        )
        if row is None:
            raise _not_found("Lead source", source_id)
        return _to_source(row)

    async def delete_source(self, tenant_id: str, source_id: UUID | str) -> None:
        """Remove one source from the tenant's dropdowns."""
        deleted = await self._delete(
            _SOURCES_TABLE,
            tenant_id,
            source_id,
            context="Deleting the lead source",
        )
        if not deleted:
            raise _not_found("Lead source", source_id)

    async def list_stages(
        self,
        tenant_id: str,
        include_inactive: bool = False,
    ) -> tuple[LeadPipelineStage, ...]:
        """Return the tenant's pipeline stages in pipeline order."""
        rows = await self._list(
            _STAGES_TABLE,
            _STAGE_COLUMNS,
            _STAGE_ORDER,
            tenant_id,
            include_inactive=include_inactive,
        )
        return tuple(_to_stage(row) for row in rows)

    async def create_stage(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        name: str,
        *,
        is_sale_stage: bool = False,
    ) -> LeadPipelineStage:
        """Append one stage to the end of the tenant's pipeline."""
        cleaned = _clean_name(name)
        if not cleaned:
            raise _blank_name("Pipeline stage")

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    # A new stage always lands last; the aggregate returns one row
                    # even for the first stage, so there is no read-then-write race
                    # inside this statement.
                    await cur.execute(
                        f"""
                        INSERT INTO {_STAGES_TABLE} (
                            tenant_id, name, position, is_sale_stage, created_by, updated_by
                        )
                        SELECT %s, %s, COALESCE(MAX(position) + 1, 0), %s, %s, %s
                        FROM {_STAGES_TABLE}
                        WHERE tenant_id = %s
                        RETURNING {_STAGE_COLUMNS}
                        """,
                        (
                            tenant_id,
                            cleaned,
                            is_sale_stage,
                            actor_id,
                            actor_id,
                            tenant_id,
                        ),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            _raise_db_error(
                exc,
                context="Creating the pipeline stage",
                duplicate="This pipeline stage is already in the list",
            )

        if row is None:
            raise DatabaseException("Creating the pipeline stage returned no row")
        return _to_stage(dict(row))

    async def update_stage(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        stage_id: UUID | str,
        patch: LeadPipelineStagePatch,
    ) -> LeadPipelineStage:
        """Rename, hide or reposition one stage."""
        values: dict[str, Any] = {}
        if patch.name is not None:
            cleaned = _clean_name(patch.name)
            if not cleaned:
                raise _blank_name("Pipeline stage")
            values["name"] = cleaned
        if patch.is_active is not None:
            values["is_active"] = patch.is_active
        if patch.is_sale_stage is not None:
            values["is_sale_stage"] = patch.is_sale_stage
        if patch.position is not None:
            values["position"] = patch.position

        row = await self._update(
            _STAGES_TABLE,
            _STAGE_COLUMNS,
            tenant_id,
            stage_id,
            values,
            actor_id,
            context="Updating the pipeline stage",
            duplicate="This pipeline stage is already in the list",
        )
        if row is None:
            raise _not_found("Pipeline stage", stage_id)
        return _to_stage(row)

    async def delete_stage(self, tenant_id: str, stage_id: UUID | str) -> None:
        """Remove one stage from the tenant's pipeline."""
        deleted = await self._delete(
            _STAGES_TABLE,
            tenant_id,
            stage_id,
            context="Deleting the pipeline stage",
        )
        if not deleted:
            raise _not_found("Pipeline stage", stage_id)

    async def reorder_stages(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        stage_ids: Sequence[UUID | str],
    ) -> tuple[LeadPipelineStage, ...]:
        """Renumber the whole pipeline to the given order in one transaction.

        The request must name every stage of the tenant exactly once; a stale
        list (someone added or removed a stage meanwhile) is refused instead of
        silently overwriting the other change.
        """
        requested = [str(stage_id) for stage_id in stage_ids]

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"SELECT id FROM {_STAGES_TABLE} WHERE tenant_id = %s FOR UPDATE",
                        (tenant_id,),
                    )
                    stored = {str(row["id"]) for row in await cur.fetchall()}
                    if len(set(requested)) != len(requested) or set(requested) != stored:
                        raise ValidationException(
                            "The pipeline changed since it was loaded; reload and try again",
                            field="stage_ids",
                        )

                    await cur.executemany(
                        f"""
                        UPDATE {_STAGES_TABLE}
                        SET position = %s, updated_by = %s, updated_at = now()
                        WHERE tenant_id = %s AND id = %s::uuid
                        """,
                        [
                            (position, actor_id, tenant_id, stage_id)
                            for position, stage_id in enumerate(requested)
                        ],
                    )
                    rows = await self._select(
                        cur,
                        _STAGES_TABLE,
                        _STAGE_COLUMNS,
                        _STAGE_ORDER,
                        tenant_id,
                        include_inactive=True,
                    )
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            _raise_db_error(
                exc,
                context="Reordering the pipeline stages",
                duplicate="This pipeline stage is already in the list",
            )

        return tuple(_to_stage(row) for row in rows)

    # --- shared statements ---------------------------------------------------

    async def _list(
        self,
        table: str,
        columns: str,
        order_by: str,
        tenant_id: str,
        *,
        include_inactive: bool,
    ) -> list[dict[str, Any]]:
        """Read one of the two option lists for a tenant."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    return await self._select(
                        cur,
                        table,
                        columns,
                        order_by,
                        tenant_id,
                        include_inactive=include_inactive,
                    )
        except Exception as exc:  # noqa: BLE001 - translated below
            logger.error(
                "Error loading %s tenant_id=%s: %s",
                table,
                tenant_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException(f"Loading the {table} options failed") from exc

    @staticmethod
    async def _select(
        cur: AsyncCursor,
        table: str,
        columns: str,
        order_by: str,
        tenant_id: str,
        *,
        include_inactive: bool,
    ) -> list[dict[str, Any]]:
        where = "tenant_id = %s" if include_inactive else "tenant_id = %s AND is_active"
        await cur.execute(
            f"SELECT {columns} FROM {table} WHERE {where} ORDER BY {order_by}",
            (tenant_id,),
        )
        return [dict(row) for row in await cur.fetchall()]

    async def _update(
        self,
        table: str,
        columns: str,
        tenant_id: str,
        row_id: UUID | str,
        values: Mapping[str, Any],
        actor_id: Optional[UUID | str],
        *,
        context: str,
        duplicate: str,
    ) -> Optional[dict[str, Any]]:
        """Patch one row; ``None`` when the id is unknown to this tenant."""
        assignments = ["updated_by = %s"]
        params: list[Any] = [actor_id]
        for column, value in values.items():
            assignments.append(f"{column} = %s")
            params.append(value)
        assignments.append("updated_at = now()")
        params.extend([tenant_id, str(row_id)])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"UPDATE {table} SET {', '.join(assignments)} "
                        f"WHERE tenant_id = %s AND id = %s::uuid "
                        f"RETURNING {columns}",
                        params,
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            _raise_db_error(exc, context=context, duplicate=duplicate)

        return dict(row) if row else None

    async def _delete(
        self,
        table: str,
        tenant_id: str,
        row_id: UUID | str,
        *,
        context: str,
    ) -> bool:
        """Remove one row; ``False`` when it was unknown to this tenant."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"DELETE FROM {table} WHERE tenant_id = %s AND id = %s::uuid RETURNING id",
                        (tenant_id, str(row_id)),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            _raise_db_error(
                exc,
                context=context,
                duplicate="This option is already in the list",
            )

        return row is not None


_lead_options_service: Optional[LeadOptionsService] = None


def get_lead_options_service() -> LeadOptionsService:
    """Return the lead options service singleton."""
    global _lead_options_service
    if _lead_options_service is None:
        _lead_options_service = LeadOptionsService()
    return _lead_options_service

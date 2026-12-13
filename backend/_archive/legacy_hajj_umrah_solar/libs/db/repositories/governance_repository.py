"""Tenant-scoped PostgreSQL persistence for Module 10 governance (sets, versions, memberships)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID, uuid4

from psycopg.errors import UniqueViolation

from backend.libs.db.connection import get_db_connection
from backend.libs.db.repositories.governance_errors import (
    GovernanceConflictError,
    GovernanceNotFoundError,
    GovernanceValidationError,
)
from backend.libs.db.repositories.row_primitives import (
    coerce_row,
    optional_uuid_to_str,
    str_to_uuid,
    uuid_to_str,
)
from backend.libs.governance.lifecycle import (
    InvalidLifecycleTransition,
    TenantLifecycleState,
    is_immutable,
    parse_lifecycle_state,
    validate_transition,
)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _map_set(row: Mapping[str, Any]) -> dict[str, Any]:
    data = coerce_row(row)
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "name": data["name"],
        "description": data.get("description"),
        "active_version_id": optional_uuid_to_str(data.get("active_version_id")),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _map_version(row: Mapping[str, Any], *, set_id_field: str) -> dict[str, Any]:
    data = coerce_row(row)
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "set_id": uuid_to_str(data[set_id_field]),
        "version_number": int(data["version_number"]),
        "lifecycle_state": str(data["lifecycle_state"]),
        "created_by": optional_uuid_to_str(data.get("created_by")),
        "validated_by": optional_uuid_to_str(data.get("validated_by")),
        "published_by": optional_uuid_to_str(data.get("published_by")),
        "activated_by": optional_uuid_to_str(data.get("activated_by")),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
        "validated_at": data.get("validated_at"),
        "published_at": data.get("published_at"),
        "activated_at": data.get("activated_at"),
        "archived_at": data.get("archived_at"),
        "supersedes_version_id": optional_uuid_to_str(data.get("supersedes_version_id")),
    }


class GovernanceRepository:
    """Async repository for Module 10 knowledge and rule governance tables."""

    # --- Knowledge sets ---

    async def list_knowledge_sets(self, tenant_id: str) -> list[dict[str, Any]]:
        query = """
        SELECT
            ks.id,
            ks.tenant_id,
            ks.name,
            ks.description,
            ks.active_version_id,
            ks.created_at,
            ks.updated_at,
            kv.version_number AS active_version_number
        FROM tenant_knowledge_sets ks
        LEFT JOIN tenant_knowledge_versions kv
          ON kv.tenant_id = ks.tenant_id
         AND kv.id = ks.active_version_id
        WHERE ks.tenant_id = %s
        ORDER BY ks.name ASC, ks.created_at ASC
        """
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, (tenant_id,))
                rows = await cur.fetchall()

        items: list[dict[str, Any]] = []
        for row in rows:
            data = coerce_row(row)
            items.append(
                {
                    "id": uuid_to_str(data["id"]),
                    "tenant_id": data["tenant_id"],
                    "name": data["name"],
                    "description": data.get("description"),
                    "active_version_id": optional_uuid_to_str(data.get("active_version_id")),
                    "active_version_number": (
                        int(data["active_version_number"])
                        if data.get("active_version_number") is not None
                        else None
                    ),
                    "created_at": data["created_at"],
                    "updated_at": data["updated_at"],
                }
            )
        return items

    async def get_knowledge_set(self, tenant_id: str, set_id: str) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT id, tenant_id, name, description, active_version_id, created_at, updated_at
            FROM tenant_knowledge_sets
            WHERE tenant_id = %s AND id = %s
            LIMIT 1
            """,
            (tenant_id, str_to_uuid(set_id, field_name="set_id")),
        )
        if row is None:
            raise GovernanceNotFoundError(f"Knowledge set not found: {set_id}")
        return _map_set(row)

    async def create_knowledge_set(
        self,
        tenant_id: str,
        *,
        name: str,
        description: Optional[str],
    ) -> dict[str, Any]:
        set_id = uuid4()
        query = """
        INSERT INTO tenant_knowledge_sets (
            id, tenant_id, name, description, active_version_id, created_at, updated_at
        ) VALUES (%s, %s, %s, %s, NULL, now(), now())
        RETURNING id, tenant_id, name, description, active_version_id, created_at, updated_at
        """
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        query,
                        (set_id, tenant_id, name.strip(), description),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except UniqueViolation as exc:
            raise GovernanceConflictError(
                f"A knowledge set named {name!r} already exists for this tenant."
            ) from exc
        return _map_set(coerce_row(row))

    # --- Knowledge versions ---

    async def list_knowledge_versions(
        self,
        tenant_id: str,
        set_id: str,
    ) -> list[dict[str, Any]]:
        await self.get_knowledge_set(tenant_id, set_id)
        query = """
        SELECT
            id, tenant_id, knowledge_set_id, version_number, lifecycle_state,
            created_by, validated_by, published_by, activated_by,
            created_at, updated_at, validated_at, published_at, activated_at,
            archived_at, supersedes_version_id
        FROM tenant_knowledge_versions
        WHERE tenant_id = %s AND knowledge_set_id = %s
        ORDER BY version_number DESC
        """
        rows = await self._fetch_all(
            tenant_id,
            query,
            (tenant_id, str_to_uuid(set_id, field_name="set_id")),
        )
        return [_map_version(row, set_id_field="knowledge_set_id") for row in rows]

    async def get_knowledge_version(
        self,
        tenant_id: str,
        version_id: str,
    ) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT
                id, tenant_id, knowledge_set_id, version_number, lifecycle_state,
                created_by, validated_by, published_by, activated_by,
                created_at, updated_at, validated_at, published_at, activated_at,
                archived_at, supersedes_version_id
            FROM tenant_knowledge_versions
            WHERE tenant_id = %s AND id = %s
            LIMIT 1
            """,
            (tenant_id, str_to_uuid(version_id, field_name="version_id")),
        )
        if row is None:
            raise GovernanceNotFoundError(f"Knowledge version not found: {version_id}")
        return _map_version(row, set_id_field="knowledge_set_id")

    async def create_knowledge_version_draft(
        self,
        tenant_id: str,
        set_id: str,
        *,
        created_by: Optional[str],
        supersedes_version_id: Optional[str] = None,
    ) -> dict[str, Any]:
        await self.get_knowledge_set(tenant_id, set_id)
        if supersedes_version_id is not None:
            parent = await self.get_knowledge_version(tenant_id, supersedes_version_id)
            if parent["set_id"] != set_id:
                raise GovernanceValidationError(
                    "Parent version belongs to a different knowledge set."
                )

        max_number = await self._max_knowledge_version_number(tenant_id, set_id)
        version_id = uuid4()
        now = _now_utc()
        created_by_uuid = (
            str_to_uuid(created_by, field_name="created_by") if created_by else None
        )
        supersedes_uuid = (
            str_to_uuid(supersedes_version_id, field_name="supersedes_version_id")
            if supersedes_version_id
            else None
        )
        query = """
        INSERT INTO tenant_knowledge_versions (
            id, tenant_id, knowledge_set_id, version_number, lifecycle_state,
            created_by, validated_by, published_by, activated_by,
            created_at, updated_at, validated_at, published_at, activated_at,
            archived_at, supersedes_version_id
        ) VALUES (
            %s, %s, %s, %s, 'DRAFT',
            %s, NULL, NULL, NULL,
            %s, %s, NULL, NULL, NULL,
            NULL, %s
        )
        RETURNING
            id, tenant_id, knowledge_set_id, version_number, lifecycle_state,
            created_by, validated_by, published_by, activated_by,
            created_at, updated_at, validated_at, published_at, activated_at,
            archived_at, supersedes_version_id
        """
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    query,
                    (
                        version_id,
                        tenant_id,
                        str_to_uuid(set_id, field_name="set_id"),
                        max_number + 1,
                        created_by_uuid,
                        now,
                        now,
                        supersedes_uuid,
                    ),
                )
                row = await cur.fetchone()
            await conn.commit()
        return _map_version(coerce_row(row), set_id_field="knowledge_set_id")

    # --- Rule sets ---

    async def list_rule_sets(self, tenant_id: str) -> list[dict[str, Any]]:
        query = """
        SELECT
            rs.id,
            rs.tenant_id,
            rs.name,
            rs.description,
            rs.active_version_id,
            rs.created_at,
            rs.updated_at,
            rv.version_number AS active_version_number
        FROM tenant_rule_sets rs
        LEFT JOIN tenant_rule_versions rv
          ON rv.tenant_id = rs.tenant_id
         AND rv.id = rs.active_version_id
        WHERE rs.tenant_id = %s
        ORDER BY rs.name ASC, rs.created_at ASC
        """
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, (tenant_id,))
                rows = await cur.fetchall()

        items: list[dict[str, Any]] = []
        for row in rows:
            data = coerce_row(row)
            items.append(
                {
                    "id": uuid_to_str(data["id"]),
                    "tenant_id": data["tenant_id"],
                    "name": data["name"],
                    "description": data.get("description"),
                    "active_version_id": optional_uuid_to_str(data.get("active_version_id")),
                    "active_version_number": (
                        int(data["active_version_number"])
                        if data.get("active_version_number") is not None
                        else None
                    ),
                    "created_at": data["created_at"],
                    "updated_at": data["updated_at"],
                }
            )
        return items

    async def get_rule_set(self, tenant_id: str, set_id: str) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT id, tenant_id, name, description, active_version_id, created_at, updated_at
            FROM tenant_rule_sets
            WHERE tenant_id = %s AND id = %s
            LIMIT 1
            """,
            (tenant_id, str_to_uuid(set_id, field_name="set_id")),
        )
        if row is None:
            raise GovernanceNotFoundError(f"Rule set not found: {set_id}")
        return _map_set(row)

    async def create_rule_set(
        self,
        tenant_id: str,
        *,
        name: str,
        description: Optional[str],
    ) -> dict[str, Any]:
        set_id = uuid4()
        query = """
        INSERT INTO tenant_rule_sets (
            id, tenant_id, name, description, active_version_id, created_at, updated_at
        ) VALUES (%s, %s, %s, %s, NULL, now(), now())
        RETURNING id, tenant_id, name, description, active_version_id, created_at, updated_at
        """
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        query,
                        (set_id, tenant_id, name.strip(), description),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except UniqueViolation as exc:
            raise GovernanceConflictError(
                f"A rule set named {name!r} already exists for this tenant."
            ) from exc
        return _map_set(coerce_row(row))

    # --- Rule versions ---

    async def list_rule_versions(self, tenant_id: str, set_id: str) -> list[dict[str, Any]]:
        await self.get_rule_set(tenant_id, set_id)
        query = """
        SELECT
            id, tenant_id, rule_set_id, version_number, lifecycle_state,
            created_by, validated_by, published_by, activated_by,
            created_at, updated_at, validated_at, published_at, activated_at,
            archived_at, supersedes_version_id
        FROM tenant_rule_versions
        WHERE tenant_id = %s AND rule_set_id = %s
        ORDER BY version_number DESC
        """
        rows = await self._fetch_all(
            tenant_id,
            query,
            (tenant_id, str_to_uuid(set_id, field_name="set_id")),
        )
        return [_map_version(row, set_id_field="rule_set_id") for row in rows]

    async def get_rule_version(self, tenant_id: str, version_id: str) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT
                id, tenant_id, rule_set_id, version_number, lifecycle_state,
                created_by, validated_by, published_by, activated_by,
                created_at, updated_at, validated_at, published_at, activated_at,
                archived_at, supersedes_version_id
            FROM tenant_rule_versions
            WHERE tenant_id = %s AND id = %s
            LIMIT 1
            """,
            (tenant_id, str_to_uuid(version_id, field_name="version_id")),
        )
        if row is None:
            raise GovernanceNotFoundError(f"Rule version not found: {version_id}")
        return _map_version(row, set_id_field="rule_set_id")

    async def create_rule_version_draft(
        self,
        tenant_id: str,
        set_id: str,
        *,
        created_by: Optional[str],
        supersedes_version_id: Optional[str] = None,
    ) -> dict[str, Any]:
        await self.get_rule_set(tenant_id, set_id)
        if supersedes_version_id is not None:
            parent = await self.get_rule_version(tenant_id, supersedes_version_id)
            if parent["set_id"] != set_id:
                raise GovernanceValidationError(
                    "Parent version belongs to a different rule set."
                )

        max_number = await self._max_rule_version_number(tenant_id, set_id)
        version_id = uuid4()
        now = _now_utc()
        created_by_uuid = (
            str_to_uuid(created_by, field_name="created_by") if created_by else None
        )
        supersedes_uuid = (
            str_to_uuid(supersedes_version_id, field_name="supersedes_version_id")
            if supersedes_version_id
            else None
        )
        query = """
        INSERT INTO tenant_rule_versions (
            id, tenant_id, rule_set_id, version_number, lifecycle_state,
            created_by, validated_by, published_by, activated_by,
            created_at, updated_at, validated_at, published_at, activated_at,
            archived_at, supersedes_version_id
        ) VALUES (
            %s, %s, %s, %s, 'DRAFT',
            %s, NULL, NULL, NULL,
            %s, %s, NULL, NULL, NULL,
            NULL, %s
        )
        RETURNING
            id, tenant_id, rule_set_id, version_number, lifecycle_state,
            created_by, validated_by, published_by, activated_by,
            created_at, updated_at, validated_at, published_at, activated_at,
            archived_at, supersedes_version_id
        """
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    query,
                    (
                        version_id,
                        tenant_id,
                        str_to_uuid(set_id, field_name="set_id"),
                        max_number + 1,
                        created_by_uuid,
                        now,
                        now,
                        supersedes_uuid,
                    ),
                )
                row = await cur.fetchone()
            await conn.commit()
        return _map_version(coerce_row(row), set_id_field="rule_set_id")

    # --- Memberships ---

    async def get_knowledge_memberships(
        self,
        tenant_id: str,
        version_id: str,
    ) -> dict[str, list[str]]:
        await self.get_knowledge_version(tenant_id, version_id)
        version_uuid = str_to_uuid(version_id, field_name="version_id")
        return {
            "country_ids": await self._list_membership_content_ids(
                tenant_id,
                "tenant_knowledge_version_countries",
                "knowledge_version_id",
                version_uuid,
                "country_id",
            ),
            "university_ids": await self._list_membership_content_ids(
                tenant_id,
                "tenant_knowledge_version_universities",
                "knowledge_version_id",
                version_uuid,
                "university_id",
            ),
            "program_ids": await self._list_membership_content_ids(
                tenant_id,
                "tenant_knowledge_version_programs",
                "knowledge_version_id",
                version_uuid,
                "program_id",
            ),
            "document_ids": await self._list_membership_content_ids(
                tenant_id,
                "tenant_knowledge_version_documents",
                "knowledge_version_id",
                version_uuid,
                "document_id",
            ),
            "faq_ids": await self._list_membership_content_ids(
                tenant_id,
                "tenant_knowledge_version_faqs",
                "knowledge_version_id",
                version_uuid,
                "faq_id",
            ),
            "instruction_ids": await self._list_membership_content_ids(
                tenant_id,
                "tenant_knowledge_version_instructions",
                "knowledge_version_id",
                version_uuid,
                "instruction_id",
            ),
        }

    async def replace_knowledge_memberships(
        self,
        tenant_id: str,
        version_id: str,
        *,
        country_ids: Sequence[str],
        university_ids: Sequence[str],
        program_ids: Sequence[str],
        document_ids: Sequence[str] = (),
        faq_ids: Sequence[str] = (),
        instruction_ids: Sequence[str] = (),
    ) -> dict[str, list[str]]:
        version = await self.get_knowledge_version(tenant_id, version_id)
        state = parse_lifecycle_state(version["lifecycle_state"])
        if is_immutable(state):
            raise GovernanceConflictError(
                "Membership cannot be changed for immutable knowledge versions."
            )

        version_uuid = str_to_uuid(version_id, field_name="version_id")
        tables = (
            ("tenant_knowledge_version_countries", "country_id", country_ids),
            ("tenant_knowledge_version_universities", "university_id", university_ids),
            ("tenant_knowledge_version_programs", "program_id", program_ids),
            ("tenant_knowledge_version_documents", "document_id", document_ids),
            ("tenant_knowledge_version_faqs", "faq_id", faq_ids),
            ("tenant_knowledge_version_instructions", "instruction_id", instruction_ids),
        )

        async with get_db_connection(tenant_id) as conn:
            try:
                for table_name, content_column, ids in tables:
                    await self._replace_membership_rows(
                        conn,
                        tenant_id=tenant_id,
                        table_name=table_name,
                        version_column="knowledge_version_id",
                        version_uuid=version_uuid,
                        content_column=content_column,
                        content_ids=ids,
                    )
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

        return await self.get_knowledge_memberships(tenant_id, version_id)

    async def get_rule_memberships(
        self,
        tenant_id: str,
        version_id: str,
    ) -> dict[str, list[str]]:
        await self.get_rule_version(tenant_id, version_id)
        version_uuid = str_to_uuid(version_id, field_name="version_id")
        return {
            "country_ids": await self._list_membership_content_ids(
                tenant_id,
                "tenant_rule_version_countries",
                "rule_version_id",
                version_uuid,
                "country_id",
            ),
            "university_ids": await self._list_membership_content_ids(
                tenant_id,
                "tenant_rule_version_universities",
                "rule_version_id",
                version_uuid,
                "university_id",
            ),
            "program_ids": await self._list_membership_content_ids(
                tenant_id,
                "tenant_rule_version_programs",
                "rule_version_id",
                version_uuid,
                "program_id",
            ),
        }

    async def replace_rule_memberships(
        self,
        tenant_id: str,
        version_id: str,
        *,
        country_ids: Sequence[str],
        university_ids: Sequence[str],
        program_ids: Sequence[str],
    ) -> dict[str, list[str]]:
        version = await self.get_rule_version(tenant_id, version_id)
        state = parse_lifecycle_state(version["lifecycle_state"])
        if is_immutable(state):
            raise GovernanceConflictError(
                "Membership cannot be changed for immutable rule versions."
            )

        version_uuid = str_to_uuid(version_id, field_name="version_id")
        tables = (
            ("tenant_rule_version_countries", "country_id", country_ids),
            ("tenant_rule_version_universities", "university_id", university_ids),
            ("tenant_rule_version_programs", "program_id", program_ids),
        )

        async with get_db_connection(tenant_id) as conn:
            try:
                for table_name, content_column, ids in tables:
                    await self._replace_membership_rows(
                        conn,
                        tenant_id=tenant_id,
                        table_name=table_name,
                        version_column="rule_version_id",
                        version_uuid=version_uuid,
                        content_column=content_column,
                        content_ids=ids,
                    )
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

        return await self.get_rule_memberships(tenant_id, version_id)

    # --- Lifecycle transitions ---

    async def transition_knowledge_version(
        self,
        tenant_id: str,
        version_id: str,
        *,
        target_state: TenantLifecycleState,
        actor_user_id: Optional[str],
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        version = await self.get_knowledge_version(tenant_id, version_id)
        current = parse_lifecycle_state(version["lifecycle_state"])
        try:
            validate_transition(current, target_state)
        except InvalidLifecycleTransition as exc:
            raise GovernanceConflictError(str(exc)) from exc

        now = _now_utc()
        fields: dict[str, Any] = {"updated_at": now, "lifecycle_state": target_state.value}
        actor_uuid = (
            str_to_uuid(actor_user_id, field_name="actor_user_id")
            if actor_user_id
            else None
        )

        if target_state is TenantLifecycleState.VALIDATED:
            fields["validated_at"] = now
            fields["validated_by"] = actor_uuid
        elif target_state is TenantLifecycleState.PUBLISHED:
            fields["published_at"] = now
            fields["published_by"] = actor_uuid
        elif target_state is TenantLifecycleState.ACTIVE:
            fields["activated_at"] = now
            fields["activated_by"] = actor_uuid
        elif target_state is TenantLifecycleState.ARCHIVED:
            fields["archived_at"] = now

        if extra_fields:
            fields.update(extra_fields)

        return await self._update_knowledge_version_row(tenant_id, version_id, fields)

    async def transition_rule_version(
        self,
        tenant_id: str,
        version_id: str,
        *,
        target_state: TenantLifecycleState,
        actor_user_id: Optional[str],
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        version = await self.get_rule_version(tenant_id, version_id)
        current = parse_lifecycle_state(version["lifecycle_state"])
        try:
            validate_transition(current, target_state)
        except InvalidLifecycleTransition as exc:
            raise GovernanceConflictError(str(exc)) from exc

        now = _now_utc()
        fields: dict[str, Any] = {"updated_at": now, "lifecycle_state": target_state.value}
        actor_uuid = (
            str_to_uuid(actor_user_id, field_name="actor_user_id")
            if actor_user_id
            else None
        )

        if target_state is TenantLifecycleState.VALIDATED:
            fields["validated_at"] = now
            fields["validated_by"] = actor_uuid
        elif target_state is TenantLifecycleState.PUBLISHED:
            fields["published_at"] = now
            fields["published_by"] = actor_uuid
        elif target_state is TenantLifecycleState.ACTIVE:
            fields["activated_at"] = now
            fields["activated_by"] = actor_uuid
        elif target_state is TenantLifecycleState.ARCHIVED:
            fields["archived_at"] = now

        if extra_fields:
            fields.update(extra_fields)

        return await self._update_rule_version_row(tenant_id, version_id, fields)

    async def insert_publication_record(
        self,
        tenant_id: str,
        *,
        version_id: str,
        published_by: str,
        published_at: datetime,
    ) -> dict[str, Any]:
        record_id = uuid4()
        query = """
        INSERT INTO publication_records (
            id, tenant_id, version_id, published_by, published_at
        ) VALUES (%s, %s, %s, %s, %s)
        RETURNING id, tenant_id, version_id, published_by, published_at
        """
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    query,
                    (
                        record_id,
                        tenant_id,
                        str_to_uuid(version_id, field_name="version_id"),
                        str_to_uuid(published_by, field_name="published_by"),
                        published_at,
                    ),
                )
                row = await cur.fetchone()
            await conn.commit()
        data = coerce_row(row)
        return {
            "id": uuid_to_str(data["id"]),
            "tenant_id": data["tenant_id"],
            "version_id": uuid_to_str(data["version_id"]),
            "published_by": uuid_to_str(data["published_by"]),
            "published_at": data["published_at"],
        }

    async def get_activation_record_by_version(
        self,
        tenant_id: str,
        version_id: str,
    ) -> Optional[dict[str, Any]]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT id, tenant_id, version_id, activated_by, activated_at
            FROM activation_records
            WHERE tenant_id = %s AND version_id = %s
            LIMIT 1
            """,
            (tenant_id, str_to_uuid(version_id, field_name="version_id")),
        )
        if row is None:
            return None
        data = coerce_row(row)
        return {
            "id": uuid_to_str(data["id"]),
            "tenant_id": data["tenant_id"],
            "version_id": uuid_to_str(data["version_id"]),
            "activated_by": uuid_to_str(data["activated_by"]),
            "activated_at": data["activated_at"],
        }

    async def activate_knowledge_version(
        self,
        tenant_id: str,
        set_id: str,
        version_id: str,
        *,
        activated_by: str,
    ) -> dict[str, Any]:
        knowledge_set = await self.get_knowledge_set(tenant_id, set_id)
        version = await self.get_knowledge_version(tenant_id, version_id)
        if version["set_id"] != set_id:
            raise GovernanceValidationError(
                "Knowledge version does not belong to the requested knowledge set."
            )

        if (
            version["lifecycle_state"] == TenantLifecycleState.ACTIVE.value
            and knowledge_set.get("active_version_id") == version_id
        ):
            existing = await self.get_activation_record_by_version(tenant_id, version_id)
            if existing is None:
                raise GovernanceConflictError(
                    "Version is ACTIVE but no activation record was found."
                )
            return existing

        current = parse_lifecycle_state(version["lifecycle_state"])
        try:
            validate_transition(current, TenantLifecycleState.ACTIVE)
        except InvalidLifecycleTransition as exc:
            raise GovernanceConflictError(str(exc)) from exc

        now = _now_utc()
        archived_version_id = knowledge_set.get("active_version_id")
        async with get_db_connection(tenant_id) as conn:
            try:
                if (
                    archived_version_id is not None
                    and archived_version_id != version_id
                ):
                    await self._archive_active_knowledge_version_on_conn(
                        conn,
                        tenant_id=tenant_id,
                        version_id=archived_version_id,
                        archived_at=now,
                    )

                await self._set_knowledge_version_active_on_conn(
                    conn,
                    tenant_id=tenant_id,
                    version_id=version_id,
                    activated_by=activated_by,
                    activated_at=now,
                )
                await self._set_knowledge_set_active_version_on_conn(
                    conn,
                    tenant_id=tenant_id,
                    set_id=set_id,
                    version_id=version_id,
                )
                record_id = uuid4()
                await self._insert_activation_record_on_conn(
                    conn,
                    record_id=record_id,
                    tenant_id=tenant_id,
                    version_id=version_id,
                    activated_by=activated_by,
                    activated_at=now,
                )
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

        record = await self.get_activation_record_by_version(tenant_id, version_id)
        if record is None:
            raise GovernanceConflictError("Activation record was not persisted.")
        return record

    async def activate_rule_version(
        self,
        tenant_id: str,
        set_id: str,
        version_id: str,
        *,
        activated_by: str,
    ) -> dict[str, Any]:
        rule_set = await self.get_rule_set(tenant_id, set_id)
        version = await self.get_rule_version(tenant_id, version_id)
        if version["set_id"] != set_id:
            raise GovernanceValidationError(
                "Rule version does not belong to the requested rule set."
            )

        if (
            version["lifecycle_state"] == TenantLifecycleState.ACTIVE.value
            and rule_set.get("active_version_id") == version_id
        ):
            existing = await self.get_activation_record_by_version(tenant_id, version_id)
            if existing is None:
                raise GovernanceConflictError(
                    "Version is ACTIVE but no activation record was found."
                )
            return existing

        current = parse_lifecycle_state(version["lifecycle_state"])
        try:
            validate_transition(current, TenantLifecycleState.ACTIVE)
        except InvalidLifecycleTransition as exc:
            raise GovernanceConflictError(str(exc)) from exc

        now = _now_utc()
        archived_version_id = rule_set.get("active_version_id")
        async with get_db_connection(tenant_id) as conn:
            try:
                if archived_version_id is not None and archived_version_id != version_id:
                    await self._archive_active_rule_version_on_conn(
                        conn,
                        tenant_id=tenant_id,
                        version_id=archived_version_id,
                        archived_at=now,
                    )

                await self._set_rule_version_active_on_conn(
                    conn,
                    tenant_id=tenant_id,
                    version_id=version_id,
                    activated_by=activated_by,
                    activated_at=now,
                )
                await self._set_rule_set_active_version_on_conn(
                    conn,
                    tenant_id=tenant_id,
                    set_id=set_id,
                    version_id=version_id,
                )
                record_id = uuid4()
                await self._insert_activation_record_on_conn(
                    conn,
                    record_id=record_id,
                    tenant_id=tenant_id,
                    version_id=version_id,
                    activated_by=activated_by,
                    activated_at=now,
                )
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

        record = await self.get_activation_record_by_version(tenant_id, version_id)
        if record is None:
            raise GovernanceConflictError("Activation record was not persisted.")
        return record

    async def archive_knowledge_version(
        self,
        tenant_id: str,
        set_id: str,
        version_id: str,
    ) -> dict[str, Any]:
        knowledge_set = await self.get_knowledge_set(tenant_id, set_id)
        version = await self.get_knowledge_version(tenant_id, version_id)
        if version["set_id"] != set_id:
            raise GovernanceValidationError(
                "Knowledge version does not belong to the requested knowledge set."
            )

        current = parse_lifecycle_state(version["lifecycle_state"])
        try:
            validate_transition(current, TenantLifecycleState.ARCHIVED)
        except InvalidLifecycleTransition as exc:
            raise GovernanceConflictError(str(exc)) from exc

        now = _now_utc()
        clear_active = knowledge_set.get("active_version_id") == version_id
        async with get_db_connection(tenant_id) as conn:
            try:
                await self._archive_active_knowledge_version_on_conn(
                    conn,
                    tenant_id=tenant_id,
                    version_id=version_id,
                    archived_at=now,
                )
                if clear_active:
                    await self._clear_knowledge_set_active_version_on_conn(
                        conn,
                        tenant_id=tenant_id,
                        set_id=set_id,
                    )
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

        return await self.get_knowledge_version(tenant_id, version_id)

    async def archive_rule_version(
        self,
        tenant_id: str,
        set_id: str,
        version_id: str,
    ) -> dict[str, Any]:
        rule_set = await self.get_rule_set(tenant_id, set_id)
        version = await self.get_rule_version(tenant_id, version_id)
        if version["set_id"] != set_id:
            raise GovernanceValidationError(
                "Rule version does not belong to the requested rule set."
            )

        current = parse_lifecycle_state(version["lifecycle_state"])
        try:
            validate_transition(current, TenantLifecycleState.ARCHIVED)
        except InvalidLifecycleTransition as exc:
            raise GovernanceConflictError(str(exc)) from exc

        now = _now_utc()
        clear_active = rule_set.get("active_version_id") == version_id
        async with get_db_connection(tenant_id) as conn:
            try:
                await self._archive_active_rule_version_on_conn(
                    conn,
                    tenant_id=tenant_id,
                    version_id=version_id,
                    archived_at=now,
                )
                if clear_active:
                    await self._clear_rule_set_active_version_on_conn(
                        conn,
                        tenant_id=tenant_id,
                        set_id=set_id,
                    )
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

        return await self.get_rule_version(tenant_id, version_id)

    async def get_governance_overview(self, tenant_id: str) -> dict[str, Any]:
        query = """
        SELECT
            (SELECT COUNT(*) FROM tenant_knowledge_countries WHERE tenant_id = %s) AS country_count,
            (
                SELECT kv.version_number
                FROM tenant_knowledge_sets ks
                JOIN tenant_knowledge_versions kv
                  ON kv.tenant_id = ks.tenant_id
                 AND kv.id = ks.active_version_id
                WHERE ks.tenant_id = %s
                ORDER BY ks.created_at ASC
                LIMIT 1
            ) AS active_knowledge_version_number,
            (
                SELECT rv.version_number
                FROM tenant_rule_sets rs
                JOIN tenant_rule_versions rv
                  ON rv.tenant_id = rs.tenant_id
                 AND rv.id = rs.active_version_id
                WHERE rs.tenant_id = %s
                ORDER BY rs.created_at ASC
                LIMIT 1
            ) AS active_rule_version_number,
            (
                SELECT COUNT(*)
                FROM tenant_knowledge_versions
                WHERE tenant_id = %s AND lifecycle_state = 'DRAFT'
            ) + (
                SELECT COUNT(*)
                FROM tenant_rule_versions
                WHERE tenant_id = %s AND lifecycle_state = 'DRAFT'
            ) AS draft_release_count
        """
        row = await self._fetch_one(
            tenant_id,
            query,
            (tenant_id, tenant_id, tenant_id, tenant_id, tenant_id),
        )
        data = coerce_row(row)
        active_knowledge = data.get("active_knowledge_version_number")
        active_rule = data.get("active_rule_version_number")
        return {
            "country_count": int(data["country_count"]),
            "active_knowledge_version": (
                f"v{int(active_knowledge)}" if active_knowledge is not None else None
            ),
            "active_rule_version": (
                f"v{int(active_rule)}" if active_rule is not None else None
            ),
            "draft_release_count": int(data["draft_release_count"]),
        }

    # --- Internal helpers ---

    async def _max_knowledge_version_number(self, tenant_id: str, set_id: str) -> int:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT COALESCE(MAX(version_number), 0) AS max_version
            FROM tenant_knowledge_versions
            WHERE tenant_id = %s AND knowledge_set_id = %s
            """,
            (tenant_id, str_to_uuid(set_id, field_name="set_id")),
        )
        return int(coerce_row(row)["max_version"])

    async def _max_rule_version_number(self, tenant_id: str, set_id: str) -> int:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT COALESCE(MAX(version_number), 0) AS max_version
            FROM tenant_rule_versions
            WHERE tenant_id = %s AND rule_set_id = %s
            """,
            (tenant_id, str_to_uuid(set_id, field_name="set_id")),
        )
        return int(coerce_row(row)["max_version"])

    async def _list_membership_content_ids(
        self,
        tenant_id: str,
        table_name: str,
        version_column: str,
        version_uuid: UUID,
        content_column: str,
    ) -> list[str]:
        query = f"""
        SELECT {content_column}
        FROM {table_name}
        WHERE tenant_id = %s AND {version_column} = %s
        ORDER BY created_at ASC
        """
        rows = await self._fetch_all(tenant_id, query, (tenant_id, version_uuid))
        return [uuid_to_str(coerce_row(row)[content_column]) for row in rows]

    async def _replace_membership_rows(
        self,
        conn: Any,
        *,
        tenant_id: str,
        table_name: str,
        version_column: str,
        version_uuid: UUID,
        content_column: str,
        content_ids: Sequence[str],
    ) -> None:
        delete_query = f"""
        DELETE FROM {table_name}
        WHERE tenant_id = %s AND {version_column} = %s
        """
        insert_query = f"""
        INSERT INTO {table_name} (
            id, tenant_id, {version_column}, {content_column}, created_at
        ) VALUES (%s, %s, %s, %s, now())
        """
        async with conn.cursor() as cur:
            await cur.execute(delete_query, (tenant_id, version_uuid))
            for content_id in content_ids:
                await cur.execute(
                    insert_query,
                    (
                        uuid4(),
                        tenant_id,
                        version_uuid,
                        str_to_uuid(content_id, field_name=content_column),
                    ),
                )

    async def _update_knowledge_version_row(
        self,
        tenant_id: str,
        version_id: str,
        fields: dict[str, Any],
    ) -> dict[str, Any]:
        assignments = ", ".join(f"{column} = %s" for column in fields)
        query = f"""
        UPDATE tenant_knowledge_versions
        SET {assignments}
        WHERE tenant_id = %s AND id = %s
        RETURNING
            id, tenant_id, knowledge_set_id, version_number, lifecycle_state,
            created_by, validated_by, published_by, activated_by,
            created_at, updated_at, validated_at, published_at, activated_at,
            archived_at, supersedes_version_id
        """
        params = tuple(fields.values()) + (
            tenant_id,
            str_to_uuid(version_id, field_name="version_id"),
        )
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params)
                row = await cur.fetchone()
            await conn.commit()
        if row is None:
            raise GovernanceNotFoundError(f"Knowledge version not found: {version_id}")
        return _map_version(coerce_row(row), set_id_field="knowledge_set_id")

    async def _update_rule_version_row(
        self,
        tenant_id: str,
        version_id: str,
        fields: dict[str, Any],
    ) -> dict[str, Any]:
        assignments = ", ".join(f"{column} = %s" for column in fields)
        query = f"""
        UPDATE tenant_rule_versions
        SET {assignments}
        WHERE tenant_id = %s AND id = %s
        RETURNING
            id, tenant_id, rule_set_id, version_number, lifecycle_state,
            created_by, validated_by, published_by, activated_by,
            created_at, updated_at, validated_at, published_at, activated_at,
            archived_at, supersedes_version_id
        """
        params = tuple(fields.values()) + (
            tenant_id,
            str_to_uuid(version_id, field_name="version_id"),
        )
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params)
                row = await cur.fetchone()
            await conn.commit()
        if row is None:
            raise GovernanceNotFoundError(f"Rule version not found: {version_id}")
        return _map_version(coerce_row(row), set_id_field="rule_set_id")

    async def _archive_active_knowledge_version_on_conn(
        self,
        conn: Any,
        *,
        tenant_id: str,
        version_id: str,
        archived_at: datetime,
    ) -> None:
        query = """
        UPDATE tenant_knowledge_versions
        SET lifecycle_state = 'ARCHIVED', archived_at = %s, updated_at = %s
        WHERE tenant_id = %s AND id = %s AND lifecycle_state = 'ACTIVE'
        """
        async with conn.cursor() as cur:
            await cur.execute(
                query,
                (
                    archived_at,
                    archived_at,
                    tenant_id,
                    str_to_uuid(version_id, field_name="version_id"),
                ),
            )

    async def _archive_active_rule_version_on_conn(
        self,
        conn: Any,
        *,
        tenant_id: str,
        version_id: str,
        archived_at: datetime,
    ) -> None:
        query = """
        UPDATE tenant_rule_versions
        SET lifecycle_state = 'ARCHIVED', archived_at = %s, updated_at = %s
        WHERE tenant_id = %s AND id = %s AND lifecycle_state = 'ACTIVE'
        """
        async with conn.cursor() as cur:
            await cur.execute(
                query,
                (
                    archived_at,
                    archived_at,
                    tenant_id,
                    str_to_uuid(version_id, field_name="version_id"),
                ),
            )

    async def _set_knowledge_version_active_on_conn(
        self,
        conn: Any,
        *,
        tenant_id: str,
        version_id: str,
        activated_by: str,
        activated_at: datetime,
    ) -> None:
        query = """
        UPDATE tenant_knowledge_versions
        SET
            lifecycle_state = 'ACTIVE',
            activated_at = %s,
            activated_by = %s,
            updated_at = %s
        WHERE tenant_id = %s AND id = %s
        """
        async with conn.cursor() as cur:
            await cur.execute(
                query,
                (
                    activated_at,
                    str_to_uuid(activated_by, field_name="activated_by"),
                    activated_at,
                    tenant_id,
                    str_to_uuid(version_id, field_name="version_id"),
                ),
            )

    async def _set_rule_version_active_on_conn(
        self,
        conn: Any,
        *,
        tenant_id: str,
        version_id: str,
        activated_by: str,
        activated_at: datetime,
    ) -> None:
        query = """
        UPDATE tenant_rule_versions
        SET
            lifecycle_state = 'ACTIVE',
            activated_at = %s,
            activated_by = %s,
            updated_at = %s
        WHERE tenant_id = %s AND id = %s
        """
        async with conn.cursor() as cur:
            await cur.execute(
                query,
                (
                    activated_at,
                    str_to_uuid(activated_by, field_name="activated_by"),
                    activated_at,
                    tenant_id,
                    str_to_uuid(version_id, field_name="version_id"),
                ),
            )

    async def _set_knowledge_set_active_version_on_conn(
        self,
        conn: Any,
        *,
        tenant_id: str,
        set_id: str,
        version_id: str,
    ) -> None:
        query = """
        UPDATE tenant_knowledge_sets
        SET active_version_id = %s, updated_at = now()
        WHERE tenant_id = %s AND id = %s
        """
        async with conn.cursor() as cur:
            await cur.execute(
                query,
                (
                    str_to_uuid(version_id, field_name="version_id"),
                    tenant_id,
                    str_to_uuid(set_id, field_name="set_id"),
                ),
            )

    async def _set_rule_set_active_version_on_conn(
        self,
        conn: Any,
        *,
        tenant_id: str,
        set_id: str,
        version_id: str,
    ) -> None:
        query = """
        UPDATE tenant_rule_sets
        SET active_version_id = %s, updated_at = now()
        WHERE tenant_id = %s AND id = %s
        """
        async with conn.cursor() as cur:
            await cur.execute(
                query,
                (
                    str_to_uuid(version_id, field_name="version_id"),
                    tenant_id,
                    str_to_uuid(set_id, field_name="set_id"),
                ),
            )

    async def _clear_knowledge_set_active_version_on_conn(
        self,
        conn: Any,
        *,
        tenant_id: str,
        set_id: str,
    ) -> None:
        query = """
        UPDATE tenant_knowledge_sets
        SET active_version_id = NULL, updated_at = now()
        WHERE tenant_id = %s AND id = %s
        """
        async with conn.cursor() as cur:
            await cur.execute(
                query,
                (tenant_id, str_to_uuid(set_id, field_name="set_id")),
            )

    async def _clear_rule_set_active_version_on_conn(
        self,
        conn: Any,
        *,
        tenant_id: str,
        set_id: str,
    ) -> None:
        query = """
        UPDATE tenant_rule_sets
        SET active_version_id = NULL, updated_at = now()
        WHERE tenant_id = %s AND id = %s
        """
        async with conn.cursor() as cur:
            await cur.execute(
                query,
                (tenant_id, str_to_uuid(set_id, field_name="set_id")),
            )

    async def _insert_activation_record_on_conn(
        self,
        conn: Any,
        *,
        record_id: UUID,
        tenant_id: str,
        version_id: str,
        activated_by: str,
        activated_at: datetime,
    ) -> None:
        query = """
        INSERT INTO activation_records (
            id, tenant_id, version_id, activated_by, activated_at
        ) VALUES (%s, %s, %s, %s, %s)
        """
        async with conn.cursor() as cur:
            await cur.execute(
                query,
                (
                    record_id,
                    tenant_id,
                    str_to_uuid(version_id, field_name="version_id"),
                    str_to_uuid(activated_by, field_name="activated_by"),
                    activated_at,
                ),
            )

    async def _fetch_one(
        self,
        tenant_id: str,
        query: str,
        params: tuple[Any, ...],
    ) -> Optional[Mapping[str, Any]]:
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params)
                return await cur.fetchone()

    async def _fetch_all(
        self,
        tenant_id: str,
        query: str,
        params: tuple[Any, ...],
    ) -> list[Mapping[str, Any]]:
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params)
                rows = await cur.fetchall()
        return list(rows)


_governance_repository: Optional[GovernanceRepository] = None


def get_governance_repository() -> GovernanceRepository:
    """Return the shared governance repository singleton."""
    global _governance_repository
    if _governance_repository is None:
        _governance_repository = GovernanceRepository()
    return _governance_repository


__all__ = [
    "GovernanceRepository",
    "get_governance_repository",
]

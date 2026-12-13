"""Tenant-scoped PostgreSQL read repository for Module 6 knowledge content."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from backend.libs.db.connection import get_db_connection
from backend.libs.db.repositories.async_bridge import run_async_task
from backend.libs.db.repositories.governed_content_id_filters import (
    GovernedContentIdFilters,
)
from backend.libs.db.repositories.row_primitives import (
    coerce_row,
    optional_uuid_to_str,
    require_tenant_id,
    str_to_uuid,
    uuid_to_str,
)
from domain.knowledge_engine.knowledge_document import (
    KnowledgeDocument,
    KnowledgeDocumentStatus,
    KnowledgeDocumentType,
)
from domain.knowledge_engine.knowledge_request import KnowledgeRequestType
from domain.knowledge_engine.knowledge_source import (
    KnowledgeAuthority,
    KnowledgeScope,
    KnowledgeSource,
    KnowledgeSourceType,
)

_SELECT_COUNTRY_BY_ID = """
SELECT
    id,
    tenant_id,
    country_code,
    country_name,
    is_active,
    is_featured,
    display_order
FROM tenant_knowledge_countries
WHERE tenant_id = %s
  AND id = %s
LIMIT 1
"""

_SELECT_UNIVERSITY_BY_ID = """
SELECT
    id,
    tenant_id,
    country_id,
    university_name,
    city,
    ranking,
    is_active
FROM tenant_knowledge_universities
WHERE tenant_id = %s
  AND id = %s
LIMIT 1
"""

_SELECT_PROGRAM_BY_ID = """
SELECT
    id,
    tenant_id,
    university_id,
    program_name,
    degree_level,
    field_of_study,
    duration,
    study_mode,
    is_active
FROM tenant_knowledge_programs
WHERE tenant_id = %s
  AND id = %s
LIMIT 1
"""

_SELECT_DOCUMENT_BY_ID = """
SELECT
    d.id,
    d.tenant_id,
    d.title,
    d.document_type,
    d.description,
    d.status,
    d.version,
    d.country_id,
    d.university_id,
    d.program_id,
    (
        SELECT c.content
        FROM knowledge_document_chunks c
        WHERE c.tenant_id = d.tenant_id
          AND c.document_id = d.id
        ORDER BY c.chunk_index ASC
        LIMIT 1
    ) AS content
FROM knowledge_documents d
WHERE d.tenant_id = %s
  AND d.id = %s
LIMIT 1
"""

_SELECT_FAQ_BY_ID = """
SELECT
    id,
    tenant_id,
    question,
    answer,
    country_id,
    university_id,
    program_id,
    category,
    priority,
    is_active
FROM knowledge_faqs
WHERE tenant_id = %s
  AND id = %s
LIMIT 1
"""

_SELECT_INSTRUCTION_BY_ID = """
SELECT
    id,
    tenant_id,
    instruction_type,
    instruction_text,
    country_id,
    university_id,
    program_id,
    priority,
    is_active
FROM knowledge_special_instructions
WHERE tenant_id = %s
  AND id = %s
LIMIT 1
"""

_PG_DOCUMENT_TYPE_MAP: dict[str, KnowledgeDocumentType] = {
    "FAQ": KnowledgeDocumentType.FAQ,
    "COUNTRY_GUIDE": KnowledgeDocumentType.COUNTRY_INFORMATION,
    "UNIVERSITY_GUIDE": KnowledgeDocumentType.UNIVERSITY_INFORMATION,
    "PROGRAM_GUIDE": KnowledgeDocumentType.PROGRAM_INFORMATION,
    "VISA_GUIDE": KnowledgeDocumentType.VISA_PROCESS,
    "SPECIAL_INSTRUCTIONS": KnowledgeDocumentType.CONSULTANT_INSTRUCTION,
    "TRAINING_MANUAL": KnowledgeDocumentType.GENERAL_KNOWLEDGE,
    "INTERNAL_POLICY": KnowledgeDocumentType.GENERAL_KNOWLEDGE,
}

_PG_DOCUMENT_STATUS_MAP: dict[str, KnowledgeDocumentStatus] = {
    "ACTIVE": KnowledgeDocumentStatus.ACTIVE,
    "DRAFT": KnowledgeDocumentStatus.DRAFT,
    "INACTIVE": KnowledgeDocumentStatus.INACTIVE,
    "ARCHIVED": KnowledgeDocumentStatus.ARCHIVED,
    "PROCESSING": KnowledgeDocumentStatus.DRAFT,
    "FAILED": KnowledgeDocumentStatus.INACTIVE,
}


@dataclass(frozen=True)
class Module6CountryContent:
    """Tenant-scoped country content reference for governance and runtime loaders."""

    tenant_id: str
    country_id: str
    country_code: str
    country_name: str


@dataclass(frozen=True)
class Module6UniversityContent:
    """Tenant-scoped university content reference with hierarchy metadata."""

    tenant_id: str
    university_id: str
    country_id: str
    university_name: str


@dataclass(frozen=True)
class Module6ProgramContent:
    """Tenant-scoped program content reference with hierarchy metadata."""

    tenant_id: str
    program_id: str
    university_id: str
    program_name: str


@dataclass(frozen=True)
class Module6FAQContent:
    """Tenant-scoped FAQ content reference."""

    tenant_id: str
    faq_id: str
    question: str
    answer: str


@dataclass(frozen=True)
class Module6InstructionContent:
    """Tenant-scoped special instruction content reference."""

    tenant_id: str
    instruction_id: str
    instruction_text: str


def _require_entity_id(value: str, *, field_name: str) -> str:
    """Reject blank entity identifiers before querying."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must not be empty or whitespace-only.")
    return value.strip()


def map_module6_country(row: Mapping[str, Any] | Any) -> Module6CountryContent:
    """Map a ``tenant_knowledge_countries`` row to ``Module6CountryContent``."""
    data = coerce_row(row)
    return Module6CountryContent(
        tenant_id=require_tenant_id(data["tenant_id"]),
        country_id=uuid_to_str(data["id"], field_name="country_id"),
        country_code=str(data["country_code"]),
        country_name=str(data["country_name"]),
    )


def map_module6_university(row: Mapping[str, Any] | Any) -> Module6UniversityContent:
    """Map a ``tenant_knowledge_universities`` row."""
    data = coerce_row(row)
    return Module6UniversityContent(
        tenant_id=require_tenant_id(data["tenant_id"]),
        university_id=uuid_to_str(data["id"], field_name="university_id"),
        country_id=uuid_to_str(data["country_id"], field_name="country_id"),
        university_name=str(data["university_name"]),
    )


def map_module6_program(row: Mapping[str, Any] | Any) -> Module6ProgramContent:
    """Map a ``tenant_knowledge_programs`` row."""
    data = coerce_row(row)
    return Module6ProgramContent(
        tenant_id=require_tenant_id(data["tenant_id"]),
        program_id=uuid_to_str(data["id"], field_name="program_id"),
        university_id=uuid_to_str(data["university_id"], field_name="university_id"),
        program_name=str(data["program_name"]),
    )


def map_module6_faq(row: Mapping[str, Any] | Any) -> Module6FAQContent:
    """Map a ``knowledge_faqs`` row."""
    data = coerce_row(row)
    return Module6FAQContent(
        tenant_id=require_tenant_id(data["tenant_id"]),
        faq_id=uuid_to_str(data["id"], field_name="faq_id"),
        question=str(data["question"]),
        answer=str(data["answer"]),
    )


def map_module6_instruction(row: Mapping[str, Any] | Any) -> Module6InstructionContent:
    """Map a ``knowledge_special_instructions`` row."""
    data = coerce_row(row)
    return Module6InstructionContent(
        tenant_id=require_tenant_id(data["tenant_id"]),
        instruction_id=uuid_to_str(data["id"], field_name="instruction_id"),
        instruction_text=str(data["instruction_text"]),
    )


def map_module6_knowledge_document(row: Mapping[str, Any] | Any) -> KnowledgeDocument:
    """Map a ``knowledge_documents`` row (with optional chunk content) to ``KnowledgeDocument``."""
    data = coerce_row(row)
    tenant_id = require_tenant_id(data["tenant_id"])
    document_id = uuid_to_str(data["id"], field_name="document_id")
    raw_document_type = data["document_type"]
    document_type = _PG_DOCUMENT_TYPE_MAP.get(
        raw_document_type
        if isinstance(raw_document_type, str)
        else getattr(raw_document_type, "value", str(raw_document_type)),
        KnowledgeDocumentType.GENERAL_KNOWLEDGE,
    )
    raw_status = data["status"]
    status = _PG_DOCUMENT_STATUS_MAP.get(
        raw_status
        if isinstance(raw_status, str)
        else getattr(raw_status, "value", str(raw_status)),
        KnowledgeDocumentStatus.ACTIVE,
    )
    content = data.get("content") or data.get("description") or data["title"]
    source = KnowledgeSource(
        source_id=f"module6_document:{tenant_id}:{document_id}",
        source_type=KnowledgeSourceType.TENANT_KNOWLEDGE,
        authority=KnowledgeAuthority.TENANT_CONFIGURED,
        scope=KnowledgeScope.TENANT_ONLY,
        tenant_id=tenant_id,
        name="Module 6 Knowledge Document",
        version=str(data["version"]) if data.get("version") is not None else None,
    )
    return KnowledgeDocument(
        document_id=document_id,
        source=source,
        document_type=document_type,
        status=status,
        title=str(data["title"]),
        content=str(content),
        version=str(data["version"]) if data.get("version") is not None else None,
    )


def _governed_uuid_list(
    governed: GovernedContentIdFilters | None,
    field: str,
) -> tuple[list[UUID] | None, bool]:
    """Return governed UUID list for SQL filtering, or short-circuit when empty."""
    if governed is None:
        return None, False
    ids = getattr(governed, field)
    if not ids:
        return [], True
    return [str_to_uuid(item, field_name=field) for item in sorted(ids)], False


def _uuid_list_or_empty(ids: frozenset[str] | None) -> list[UUID]:
    if not ids:
        return []
    return [str_to_uuid(item, field_name="id") for item in sorted(ids)]


def _append_name_filter(
    sql: list[str],
    params: list[Any],
    *,
    column: str,
    value: str | None,
) -> None:
    if not value or not str(value).strip():
        return
    pattern = f"%{str(value).strip()}%"
    sql.append(f"AND {column} ILIKE %s")
    params.append(pattern)


def _append_text_filter(
    sql: list[str],
    params: list[Any],
    *,
    columns: Sequence[str],
    value: str | None,
) -> None:
    if not value or not str(value).strip():
        return
    pattern = f"%{str(value).strip()}%"
    clauses = " OR ".join(f"{column} ILIKE %s" for column in columns)
    sql.append(f"AND ({clauses})")
    params.extend([pattern] * len(columns))


def _document_types_for_request(
    request_type: KnowledgeRequestType,
) -> list[str]:
    mapping = {
        KnowledgeRequestType.VISA_PROCESS: ["VISA_GUIDE"],
        KnowledgeRequestType.DOCUMENT_REQUIREMENTS: [
            "COUNTRY_GUIDE",
            "UNIVERSITY_GUIDE",
            "PROGRAM_GUIDE",
            "TRAINING_MANUAL",
            "INTERNAL_POLICY",
        ],
        KnowledgeRequestType.ELIGIBILITY_REQUIREMENTS: [
            "COUNTRY_GUIDE",
            "UNIVERSITY_GUIDE",
            "PROGRAM_GUIDE",
        ],
    }
    return mapping.get(request_type, [])


def _map_country_retrieval_record(row: Mapping[str, Any]) -> dict[str, Any]:
    country_id = uuid_to_str(row["id"], field_name="country_id")
    country_name = str(row["country_name"])
    country_code = str(row["country_code"])
    return {
        "document_id": country_id,
        "id": country_id,
        "country_id": country_id,
        "title": country_name,
        "content": f"{country_name} ({country_code})",
        "country": country_name,
        "document_type": KnowledgeDocumentType.COUNTRY_INFORMATION.value,
    }


def _map_university_retrieval_record(row: Mapping[str, Any]) -> dict[str, Any]:
    university_id = uuid_to_str(row["id"], field_name="university_id")
    university_name = str(row["university_name"])
    country_name = row.get("country_name")
    return {
        "document_id": university_id,
        "id": university_id,
        "university_id": university_id,
        "country_id": optional_uuid_to_str(row.get("country_id"), field_name="country_id"),
        "title": university_name,
        "content": university_name,
        "country": str(country_name) if country_name else None,
        "university": university_name,
        "document_type": KnowledgeDocumentType.UNIVERSITY_INFORMATION.value,
    }


def _map_program_retrieval_record(row: Mapping[str, Any]) -> dict[str, Any]:
    program_id = uuid_to_str(row["id"], field_name="program_id")
    program_name = str(row["program_name"])
    university_name = row.get("university_name")
    country_name = row.get("country_name")
    return {
        "document_id": program_id,
        "id": program_id,
        "program_id": program_id,
        "university_id": optional_uuid_to_str(row.get("university_id"), field_name="university_id"),
        "title": program_name,
        "content": program_name,
        "country": str(country_name) if country_name else None,
        "university": str(university_name) if university_name else None,
        "program": program_name,
        "document_type": KnowledgeDocumentType.PROGRAM_INFORMATION.value,
    }


def _map_faq_retrieval_record(row: Mapping[str, Any]) -> dict[str, Any]:
    faq_id = uuid_to_str(row["id"], field_name="faq_id")
    question = str(row["question"])
    answer = str(row["answer"])
    return {
        "document_id": faq_id,
        "id": faq_id,
        "faq_id": faq_id,
        "title": question,
        "content": answer,
        "document_type": KnowledgeDocumentType.FAQ.value,
    }


def _map_instruction_retrieval_record(row: Mapping[str, Any]) -> dict[str, Any]:
    instruction_id = uuid_to_str(row["id"], field_name="instruction_id")
    instruction_text = str(row["instruction_text"])
    return {
        "document_id": instruction_id,
        "id": instruction_id,
        "instruction_id": instruction_id,
        "title": "Consultant instruction",
        "content": instruction_text,
        "document_type": KnowledgeDocumentType.CONSULTANT_INSTRUCTION.value,
    }


def _map_program_fee_retrieval_record(row: Mapping[str, Any]) -> dict[str, Any]:
    fee_id = uuid_to_str(row["id"], field_name="document_id")
    program_id = uuid_to_str(row["program_id"], field_name="program_id")
    program_name = str(row["program_name"])
    amount = row["amount"]
    currency = row.get("currency") or ""
    fee_type = str(row["fee_type"])
    return {
        "document_id": fee_id,
        "id": fee_id,
        "program_id": program_id,
        "title": f"{program_name} {fee_type}",
        "content": f"{program_name} {fee_type}: {amount} {currency}".strip(),
        "program": program_name,
        "document_type": KnowledgeDocumentType.FEES_AND_COSTS.value,
    }


def _map_program_intake_retrieval_record(row: Mapping[str, Any]) -> dict[str, Any]:
    intake_id = uuid_to_str(row["id"], field_name="document_id")
    program_id = uuid_to_str(row["program_id"], field_name="program_id")
    program_name = str(row["program_name"])
    intake_name = str(row["intake_name"])
    return {
        "document_id": intake_id,
        "id": intake_id,
        "program_id": program_id,
        "title": f"{program_name} {intake_name}",
        "content": intake_name,
        "program": program_name,
        "document_type": KnowledgeDocumentType.INTAKE_INFORMATION.value,
    }


def _map_scholarship_retrieval_record(row: Mapping[str, Any]) -> dict[str, Any]:
    scholarship_id = uuid_to_str(row["id"], field_name="document_id")
    name = str(row["scholarship_name"])
    description = str(row.get("description") or name)
    return {
        "document_id": scholarship_id,
        "id": scholarship_id,
        "title": name,
        "content": description,
        "document_type": KnowledgeDocumentType.SCHOLARSHIP_INFORMATION.value,
    }


def _map_english_test_retrieval_record(row: Mapping[str, Any]) -> dict[str, Any]:
    requirement_id = uuid_to_str(row["id"], field_name="document_id")
    test_type = str(row["test_type"])
    minimum_score = row.get("minimum_score") or row.get("overall_score")
    return {
        "document_id": requirement_id,
        "id": requirement_id,
        "title": test_type,
        "content": f"{test_type} minimum score: {minimum_score}",
        "document_type": KnowledgeDocumentType.ENGLISH_TEST_REQUIREMENTS.value,
    }


def _map_document_retrieval_record(row: Mapping[str, Any]) -> dict[str, Any]:
    document = map_module6_knowledge_document(row)
    return {
        "document_id": document.document_id,
        "id": document.document_id,
        "title": document.title,
        "content": document.content,
        "document_type": document.document_type.value,
    }


class Module6ContentRepository:
    """
    Shared tenant-scoped read repository for Module 6 structured and unstructured content.

    Consumed by runtime data sources, publication content validation, and structured
    retrieval adapters. Performs reads only.
    """

    def get_country(
        self,
        *,
        tenant_id: str,
        country_id: str,
    ) -> Optional[Module6CountryContent]:
        """Return a tenant-scoped country, or None when missing."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        scoped_country_id = _require_entity_id(country_id, field_name="country_id")
        return run_async_task(
            self._fetch_one_async(
                tenant_id=scoped_tenant_id,
                entity_id=scoped_country_id,
                query=_SELECT_COUNTRY_BY_ID,
                mapper=map_module6_country,
                field_name="country_id",
            )
        )

    def get_university(
        self,
        *,
        tenant_id: str,
        university_id: str,
    ) -> Optional[Module6UniversityContent]:
        """Return a tenant-scoped university, or None when missing."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        scoped_university_id = _require_entity_id(
            university_id,
            field_name="university_id",
        )
        return run_async_task(
            self._fetch_one_async(
                tenant_id=scoped_tenant_id,
                entity_id=scoped_university_id,
                query=_SELECT_UNIVERSITY_BY_ID,
                mapper=map_module6_university,
                field_name="university_id",
            )
        )

    def get_program(
        self,
        *,
        tenant_id: str,
        program_id: str,
    ) -> Optional[Module6ProgramContent]:
        """Return a tenant-scoped program, or None when missing."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        scoped_program_id = _require_entity_id(program_id, field_name="program_id")
        return run_async_task(
            self._fetch_one_async(
                tenant_id=scoped_tenant_id,
                entity_id=scoped_program_id,
                query=_SELECT_PROGRAM_BY_ID,
                mapper=map_module6_program,
                field_name="program_id",
            )
        )

    def get_document(
        self,
        *,
        tenant_id: str,
        document_id: str,
    ) -> Optional[KnowledgeDocument]:
        """Return a tenant-scoped knowledge document, or None when missing."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        scoped_document_id = _require_entity_id(document_id, field_name="document_id")
        return run_async_task(
            self._fetch_one_async(
                tenant_id=scoped_tenant_id,
                entity_id=scoped_document_id,
                query=_SELECT_DOCUMENT_BY_ID,
                mapper=map_module6_knowledge_document,
                field_name="document_id",
            )
        )

    def get_faq(
        self,
        *,
        tenant_id: str,
        faq_id: str,
    ) -> Optional[Module6FAQContent]:
        """Return a tenant-scoped FAQ, or None when missing."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        scoped_faq_id = _require_entity_id(faq_id, field_name="faq_id")
        return run_async_task(
            self._fetch_one_async(
                tenant_id=scoped_tenant_id,
                entity_id=scoped_faq_id,
                query=_SELECT_FAQ_BY_ID,
                mapper=map_module6_faq,
                field_name="faq_id",
            )
        )

    def get_instruction(
        self,
        *,
        tenant_id: str,
        instruction_id: str,
    ) -> Optional[Module6InstructionContent]:
        """Return a tenant-scoped special instruction, or None when missing."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        scoped_instruction_id = _require_entity_id(
            instruction_id,
            field_name="instruction_id",
        )
        return run_async_task(
            self._fetch_one_async(
                tenant_id=scoped_tenant_id,
                entity_id=scoped_instruction_id,
                query=_SELECT_INSTRUCTION_BY_ID,
                mapper=map_module6_instruction,
                field_name="instruction_id",
            )
        )

    def find_countries(
        self,
        *,
        tenant_id: str,
        query: str,
        country: str | None = None,
        topics: tuple[str, ...] = (),
        governed_content_ids: GovernedContentIdFilters | None = None,
    ) -> tuple[dict[str, Any], ...]:
        """Return tenant-scoped country records for structured retrieval."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        allowed_ids, short_circuit = _governed_uuid_list(
            governed_content_ids,
            "country_ids",
        )
        if short_circuit:
            return ()

        sql = [
            "SELECT id, tenant_id, country_code, country_name",
            "FROM tenant_knowledge_countries",
            "WHERE tenant_id = %s AND is_active = true",
        ]
        params: list[Any] = [scoped_tenant_id]
        if allowed_ids is not None:
            sql.append("AND id = ANY(%s)")
            params.append(allowed_ids)
        _append_name_filter(sql, params, column="country_name", value=country or query)
        sql.append("ORDER BY country_name")
        rows = run_async_task(
            self._fetch_many_async(
                tenant_id=scoped_tenant_id,
                query="\n".join(sql),
                params=tuple(params),
            )
        )
        return tuple(_map_country_retrieval_record(row) for row in rows)

    def find_universities(
        self,
        *,
        tenant_id: str,
        query: str,
        country: str | None = None,
        university: str | None = None,
        topics: tuple[str, ...] = (),
        governed_content_ids: GovernedContentIdFilters | None = None,
    ) -> tuple[dict[str, Any], ...]:
        """Return tenant-scoped university records for structured retrieval."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        allowed_ids, short_circuit = _governed_uuid_list(
            governed_content_ids,
            "university_ids",
        )
        if short_circuit:
            return ()

        sql = [
            "SELECT u.id, u.tenant_id, u.country_id, u.university_name, c.country_name",
            "FROM tenant_knowledge_universities u",
            "LEFT JOIN tenant_knowledge_countries c",
            "  ON c.tenant_id = u.tenant_id AND c.id = u.country_id",
            "WHERE u.tenant_id = %s AND u.is_active = true",
        ]
        params: list[Any] = [scoped_tenant_id]
        if allowed_ids is not None:
            sql.append("AND u.id = ANY(%s)")
            params.append(allowed_ids)
        _append_name_filter(sql, params, column="c.country_name", value=country)
        _append_name_filter(
            sql,
            params,
            column="u.university_name",
            value=university or query,
        )
        sql.append("ORDER BY u.university_name")
        rows = run_async_task(
            self._fetch_many_async(
                tenant_id=scoped_tenant_id,
                query="\n".join(sql),
                params=tuple(params),
            )
        )
        return tuple(_map_university_retrieval_record(row) for row in rows)

    def find_programs(
        self,
        *,
        tenant_id: str,
        query: str,
        country: str | None = None,
        university: str | None = None,
        program: str | None = None,
        topics: tuple[str, ...] = (),
        governed_content_ids: GovernedContentIdFilters | None = None,
    ) -> tuple[dict[str, Any], ...]:
        """Return tenant-scoped program records for structured retrieval."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        allowed_ids, short_circuit = _governed_uuid_list(
            governed_content_ids,
            "program_ids",
        )
        if short_circuit:
            return ()

        sql = [
            "SELECT p.id, p.tenant_id, p.university_id, p.program_name,",
            "       u.university_name, c.country_name",
            "FROM tenant_knowledge_programs p",
            "JOIN tenant_knowledge_universities u",
            "  ON u.tenant_id = p.tenant_id AND u.id = p.university_id",
            "LEFT JOIN tenant_knowledge_countries c",
            "  ON c.tenant_id = u.tenant_id AND c.id = u.country_id",
            "WHERE p.tenant_id = %s AND p.is_active = true",
        ]
        params: list[Any] = [scoped_tenant_id]
        if allowed_ids is not None:
            sql.append("AND p.id = ANY(%s)")
            params.append(allowed_ids)
        _append_name_filter(sql, params, column="c.country_name", value=country)
        _append_name_filter(sql, params, column="u.university_name", value=university)
        _append_name_filter(sql, params, column="p.program_name", value=program or query)
        sql.append("ORDER BY p.program_name")
        rows = run_async_task(
            self._fetch_many_async(
                tenant_id=scoped_tenant_id,
                query="\n".join(sql),
                params=tuple(params),
            )
        )
        return tuple(_map_program_retrieval_record(row) for row in rows)

    def find_faqs(
        self,
        *,
        tenant_id: str,
        query: str,
        country: str | None = None,
        university: str | None = None,
        program: str | None = None,
        topics: tuple[str, ...] = (),
        governed_content_ids: GovernedContentIdFilters | None = None,
    ) -> tuple[dict[str, Any], ...]:
        """Return tenant-scoped FAQ records for structured retrieval."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        allowed_ids, short_circuit = _governed_uuid_list(
            governed_content_ids,
            "faq_ids",
        )
        if short_circuit:
            return ()

        sql = [
            "SELECT f.id, f.tenant_id, f.question, f.answer,",
            "       f.country_id, f.university_id, f.program_id",
            "FROM knowledge_faqs f",
            "WHERE f.tenant_id = %s AND f.is_active = true",
        ]
        params: list[Any] = [scoped_tenant_id]
        if allowed_ids is not None:
            sql.append("AND f.id = ANY(%s)")
            params.append(allowed_ids)
        _append_text_filter(
            sql,
            params,
            columns=("f.question", "f.answer"),
            value=query,
        )
        sql.append("ORDER BY f.priority DESC, f.question")
        rows = run_async_task(
            self._fetch_many_async(
                tenant_id=scoped_tenant_id,
                query="\n".join(sql),
                params=tuple(params),
            )
        )
        return tuple(_map_faq_retrieval_record(row) for row in rows)

    def find_instructions(
        self,
        *,
        tenant_id: str,
        query: str,
        country: str | None = None,
        university: str | None = None,
        program: str | None = None,
        topics: tuple[str, ...] = (),
        governed_content_ids: GovernedContentIdFilters | None = None,
    ) -> tuple[dict[str, Any], ...]:
        """Return tenant-scoped special instruction records for structured retrieval."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        allowed_ids, short_circuit = _governed_uuid_list(
            governed_content_ids,
            "instruction_ids",
        )
        if short_circuit:
            return ()

        sql = [
            "SELECT i.id, i.tenant_id, i.instruction_text,",
            "       i.country_id, i.university_id, i.program_id",
            "FROM knowledge_special_instructions i",
            "WHERE i.tenant_id = %s AND i.is_active = true",
        ]
        params: list[Any] = [scoped_tenant_id]
        if allowed_ids is not None:
            sql.append("AND i.id = ANY(%s)")
            params.append(allowed_ids)
        _append_text_filter(sql, params, columns=("i.instruction_text",), value=query)
        sql.append("ORDER BY i.priority DESC, i.instruction_text")
        rows = run_async_task(
            self._fetch_many_async(
                tenant_id=scoped_tenant_id,
                query="\n".join(sql),
                params=tuple(params),
            )
        )
        return tuple(_map_instruction_retrieval_record(row) for row in rows)

    def find_requirements(
        self,
        *,
        tenant_id: str,
        query: str,
        request_type: KnowledgeRequestType,
        country: str | None = None,
        university: str | None = None,
        program: str | None = None,
        topics: tuple[str, ...] = (),
        governed_content_ids: GovernedContentIdFilters | None = None,
    ) -> tuple[dict[str, Any], ...]:
        """Return tenant-scoped requirement records for structured retrieval."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        if request_type is KnowledgeRequestType.FEES_AND_COSTS:
            return self._find_program_fees(
                tenant_id=scoped_tenant_id,
                query=query,
                program=program,
                governed_content_ids=governed_content_ids,
            )
        if request_type is KnowledgeRequestType.INTAKE_INFORMATION:
            return self._find_program_intakes(
                tenant_id=scoped_tenant_id,
                query=query,
                program=program,
                governed_content_ids=governed_content_ids,
            )
        if request_type is KnowledgeRequestType.SCHOLARSHIP_INFORMATION:
            return self._find_program_scholarships(
                tenant_id=scoped_tenant_id,
                query=query,
                governed_content_ids=governed_content_ids,
            )
        if request_type is KnowledgeRequestType.ENGLISH_TEST_REQUIREMENTS:
            return self._find_english_test_requirements(
                tenant_id=scoped_tenant_id,
                query=query,
                governed_content_ids=governed_content_ids,
            )
        return self._find_governed_documents(
            tenant_id=scoped_tenant_id,
            query=query,
            request_type=request_type,
            governed_content_ids=governed_content_ids,
        )

    def _find_program_fees(
        self,
        *,
        tenant_id: str,
        query: str,
        program: str | None,
        governed_content_ids: GovernedContentIdFilters | None,
    ) -> tuple[dict[str, Any], ...]:
        allowed_program_ids, short_circuit = _governed_uuid_list(
            governed_content_ids,
            "program_ids",
        )
        if short_circuit:
            return ()

        sql = [
            "SELECT pf.id, pf.tenant_id, pf.program_id, pf.fee_type, pf.amount,",
            "       pf.currency, pf.period, p.program_name",
            "FROM program_fees pf",
            "JOIN tenant_knowledge_programs p",
            "  ON p.tenant_id = pf.tenant_id AND p.id = pf.program_id",
            "WHERE pf.tenant_id = %s AND pf.is_active = true",
        ]
        params: list[Any] = [tenant_id]
        if allowed_program_ids is not None:
            sql.append("AND pf.program_id = ANY(%s)")
            params.append(allowed_program_ids)
        _append_name_filter(sql, params, column="p.program_name", value=program or query)
        sql.append("ORDER BY p.program_name, pf.fee_type")
        rows = run_async_task(
            self._fetch_many_async(
                tenant_id=tenant_id,
                query="\n".join(sql),
                params=tuple(params),
            )
        )
        return tuple(_map_program_fee_retrieval_record(row) for row in rows)

    def _find_program_intakes(
        self,
        *,
        tenant_id: str,
        query: str,
        program: str | None,
        governed_content_ids: GovernedContentIdFilters | None,
    ) -> tuple[dict[str, Any], ...]:
        allowed_program_ids, short_circuit = _governed_uuid_list(
            governed_content_ids,
            "program_ids",
        )
        if short_circuit:
            return ()

        sql = [
            "SELECT pi.id, pi.tenant_id, pi.program_id, pi.intake_name,",
            "       pi.intake_year, pi.application_deadline, p.program_name",
            "FROM program_intakes pi",
            "JOIN tenant_knowledge_programs p",
            "  ON p.tenant_id = pi.tenant_id AND p.id = pi.program_id",
            "WHERE pi.tenant_id = %s AND pi.is_active = true",
        ]
        params: list[Any] = [tenant_id]
        if allowed_program_ids is not None:
            sql.append("AND pi.program_id = ANY(%s)")
            params.append(allowed_program_ids)
        _append_name_filter(sql, params, column="p.program_name", value=program or query)
        sql.append("ORDER BY p.program_name, pi.intake_name")
        rows = run_async_task(
            self._fetch_many_async(
                tenant_id=tenant_id,
                query="\n".join(sql),
                params=tuple(params),
            )
        )
        return tuple(_map_program_intake_retrieval_record(row) for row in rows)

    def _find_program_scholarships(
        self,
        *,
        tenant_id: str,
        query: str,
        governed_content_ids: GovernedContentIdFilters | None,
    ) -> tuple[dict[str, Any], ...]:
        if governed_content_ids is not None and not (
            governed_content_ids.program_ids
            or governed_content_ids.university_ids
            or governed_content_ids.country_ids
        ):
            return ()

        sql = [
            "SELECT ps.id, ps.tenant_id, ps.program_id, ps.university_id, ps.country_id,",
            "       ps.scholarship_name, ps.description, ps.amount, ps.currency",
            "FROM program_scholarships ps",
            "WHERE ps.tenant_id = %s AND ps.is_active = true",
        ]
        params: list[Any] = [tenant_id]
        if governed_content_ids is not None:
            sql.append(
                "AND ("
                "(ps.country_id IS NOT NULL AND ps.country_id = ANY(%s)) "
                "OR (ps.university_id IS NOT NULL AND ps.university_id = ANY(%s)) "
                "OR (ps.program_id IS NOT NULL AND ps.program_id = ANY(%s))"
                ")"
            )
            params.extend(
                [
                    _uuid_list_or_empty(governed_content_ids.country_ids),
                    _uuid_list_or_empty(governed_content_ids.university_ids),
                    _uuid_list_or_empty(governed_content_ids.program_ids),
                ]
            )
        _append_text_filter(
            sql,
            params,
            columns=("ps.scholarship_name", "ps.description"),
            value=query,
        )
        sql.append("ORDER BY ps.scholarship_name")
        rows = run_async_task(
            self._fetch_many_async(
                tenant_id=tenant_id,
                query="\n".join(sql),
                params=tuple(params),
            )
        )
        return tuple(_map_scholarship_retrieval_record(row) for row in rows)

    def _find_english_test_requirements(
        self,
        *,
        tenant_id: str,
        query: str,
        governed_content_ids: GovernedContentIdFilters | None,
    ) -> tuple[dict[str, Any], ...]:
        if governed_content_ids is not None and not (
            governed_content_ids.country_ids
            or governed_content_ids.university_ids
            or governed_content_ids.program_ids
        ):
            return ()

        sql = [
            "SELECT et.id, et.tenant_id, et.country_id, et.university_id, et.program_id,",
            "       et.test_type, et.overall_score, et.minimum_score",
            "FROM english_test_requirements et",
            "WHERE et.tenant_id = %s AND et.is_active = true AND et.is_accepted = true",
        ]
        params: list[Any] = [tenant_id]
        if governed_content_ids is not None:
            sql.append(
                "AND ("
                "(et.country_id IS NOT NULL AND et.country_id = ANY(%s)) "
                "OR (et.university_id IS NOT NULL AND et.university_id = ANY(%s)) "
                "OR (et.program_id IS NOT NULL AND et.program_id = ANY(%s))"
                ")"
            )
            params.extend(
                [
                    _uuid_list_or_empty(governed_content_ids.country_ids),
                    _uuid_list_or_empty(governed_content_ids.university_ids),
                    _uuid_list_or_empty(governed_content_ids.program_ids),
                ]
            )
        _append_text_filter(sql, params, columns=("et.test_type",), value=query)
        sql.append("ORDER BY et.test_type")
        rows = run_async_task(
            self._fetch_many_async(
                tenant_id=tenant_id,
                query="\n".join(sql),
                params=tuple(params),
            )
        )
        return tuple(_map_english_test_retrieval_record(row) for row in rows)

    def _find_governed_documents(
        self,
        *,
        tenant_id: str,
        query: str,
        request_type: KnowledgeRequestType,
        governed_content_ids: GovernedContentIdFilters | None,
    ) -> tuple[dict[str, Any], ...]:
        allowed_document_ids, short_circuit = _governed_uuid_list(
            governed_content_ids,
            "document_ids",
        )
        if short_circuit:
            return ()

        document_types = _document_types_for_request(request_type)
        sql = [
            "SELECT d.id, d.tenant_id, d.title, d.document_type, d.description, d.status,",
            "       d.version, d.country_id, d.university_id, d.program_id,",
            "       (",
            "           SELECT c.content",
            "           FROM knowledge_document_chunks c",
            "           WHERE c.tenant_id = d.tenant_id",
            "             AND c.document_id = d.id",
            "           ORDER BY c.chunk_index ASC",
            "           LIMIT 1",
            "       ) AS content",
            "FROM knowledge_documents d",
            "WHERE d.tenant_id = %s",
        ]
        params: list[Any] = [tenant_id]
        if allowed_document_ids is not None:
            sql.append("AND d.id = ANY(%s)")
            params.append(allowed_document_ids)
        if document_types:
            sql.append("AND d.document_type = ANY(%s)")
            params.append(document_types)
        _append_text_filter(
            sql,
            params,
            columns=("d.title", "d.description"),
            value=query,
        )
        sql.append("ORDER BY d.title")
        rows = run_async_task(
            self._fetch_many_async(
                tenant_id=tenant_id,
                query="\n".join(sql),
                params=tuple(params),
            )
        )
        return tuple(_map_document_retrieval_record(row) for row in rows)

    async def _fetch_many_async(
        self,
        *,
        tenant_id: str,
        query: str,
        params: tuple[Any, ...],
    ) -> list[Mapping[str, Any]]:
        """Execute a tenant-scoped multi-row read."""
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params)
                rows = await cur.fetchall()
        return [coerce_row(row) for row in rows]

    async def _fetch_one_async(
        self,
        *,
        tenant_id: str,
        entity_id: str,
        query: str,
        mapper: Any,
        field_name: str,
    ) -> Any | None:
        """Execute a tenant-scoped single-row read and map the result."""
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    query,
                    (tenant_id, str_to_uuid(entity_id, field_name=field_name)),
                )
                row = await cur.fetchone()

        if row is None:
            return None

        return mapper(row)


__all__ = [
    "Module6ContentRepository",
    "Module6CountryContent",
    "Module6FAQContent",
    "Module6InstructionContent",
    "Module6ProgramContent",
    "Module6UniversityContent",
    "map_module6_country",
    "map_module6_faq",
    "map_module6_instruction",
    "map_module6_knowledge_document",
    "map_module6_program",
    "map_module6_university",
]

"""Tenant-scoped PostgreSQL CRUD for Module 6 structured knowledge catalog tables."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID, uuid4

from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.types.json import Json

from backend.libs.db.connection import get_db_connection
from backend.libs.db.repositories.row_primitives import (
    coerce_row,
    optional_str,
    optional_uuid_to_str,
    parse_jsonb_string_array,
    str_to_uuid,
    uuid_to_str,
)


from backend.libs.db.repositories.structured_knowledge_errors import (
    StructuredKnowledgeConflictError,
    StructuredKnowledgeNotFoundError,
)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _map_country(row: Mapping[str, Any]) -> dict[str, Any]:
    data = coerce_row(row)
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "country_code": data["country_code"],
        "country_name": data["country_name"],
        "is_active": bool(data["is_active"]),
        "is_featured": bool(data["is_featured"]),
        "display_order": int(data["display_order"]),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _map_university(row: Mapping[str, Any]) -> dict[str, Any]:
    data = coerce_row(row)
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "country_id": uuid_to_str(data["country_id"]),
        "university_name": data["university_name"],
        "city": optional_str(data.get("city")),
        "ranking": int(data["ranking"]) if data.get("ranking") is not None else None,
        "is_active": bool(data["is_active"]),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _map_program(row: Mapping[str, Any]) -> dict[str, Any]:
    data = coerce_row(row)
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "university_id": uuid_to_str(data["university_id"]),
        "program_name": data["program_name"],
        "degree_level": optional_str(data.get("degree_level")),
        "field_of_study": optional_str(data.get("field_of_study")),
        "duration": optional_str(data.get("duration")),
        "study_mode": optional_str(data.get("study_mode")),
        "is_active": bool(data["is_active"]),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _map_intake(row: Mapping[str, Any]) -> dict[str, Any]:
    data = coerce_row(row)
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "program_id": uuid_to_str(data["program_id"]),
        "intake_name": data["intake_name"],
        "intake_year": int(data["intake_year"]) if data.get("intake_year") is not None else None,
        "application_open_date": data.get("application_open_date"),
        "application_deadline": data.get("application_deadline"),
        "course_start_date": data.get("course_start_date"),
        "is_open": bool(data["is_open"]),
        "is_active": bool(data["is_active"]),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _decimal_to_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def _map_fee(row: Mapping[str, Any]) -> dict[str, Any]:
    data = coerce_row(row)
    amount = data["amount"]
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "program_id": uuid_to_str(data["program_id"]),
        "fee_type": data["fee_type"],
        "amount": _decimal_to_str(amount),
        "currency": data["currency"],
        "period": optional_str(data.get("period")),
        "academic_year": optional_str(data.get("academic_year")),
        "is_active": bool(data["is_active"]),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _map_program_eligibility(row: Mapping[str, Any]) -> dict[str, Any]:
    data = coerce_row(row)
    accepted_majors = parse_jsonb_string_array(
        data.get("accepted_majors"),
        field_name="accepted_majors",
    )
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "program_id": uuid_to_str(data["program_id"]),
        "minimum_qualification_level": optional_str(data.get("minimum_qualification_level")),
        "minimum_percentage": _decimal_to_str(data.get("minimum_percentage")),
        "minimum_cgpa": _decimal_to_str(data.get("minimum_cgpa")),
        "required_major": optional_str(data.get("required_major")),
        "accepted_majors": list(accepted_majors),
        "minimum_english_score": _decimal_to_str(data.get("minimum_english_score")),
        "work_experience_required": bool(data["work_experience_required"]),
        "minimum_work_experience_years": (
            int(data["minimum_work_experience_years"])
            if data.get("minimum_work_experience_years") is not None
            else None
        ),
        "backlogs_allowed": bool(data["backlogs_allowed"]),
        "maximum_backlogs": (
            int(data["maximum_backlogs"]) if data.get("maximum_backlogs") is not None else None
        ),
        "study_gap_allowed": bool(data["study_gap_allowed"]),
        "maximum_study_gap_years": (
            int(data["maximum_study_gap_years"])
            if data.get("maximum_study_gap_years") is not None
            else None
        ),
        "is_active": bool(data["is_active"]),
        "notes": optional_str(data.get("notes")),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _map_english_test(row: Mapping[str, Any]) -> dict[str, Any]:
    data = coerce_row(row)
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "country_id": optional_uuid_to_str(data.get("country_id")),
        "university_id": optional_uuid_to_str(data.get("university_id")),
        "program_id": optional_uuid_to_str(data.get("program_id")),
        "test_type": data["test_type"],
        "overall_score": _decimal_to_str(data.get("overall_score")),
        "listening_score": _decimal_to_str(data.get("listening_score")),
        "reading_score": _decimal_to_str(data.get("reading_score")),
        "writing_score": _decimal_to_str(data.get("writing_score")),
        "speaking_score": _decimal_to_str(data.get("speaking_score")),
        "minimum_score": _decimal_to_str(data.get("minimum_score")),
        "maximum_age_months": (
            int(data["maximum_age_months"]) if data.get("maximum_age_months") is not None else None
        ),
        "is_accepted": bool(data["is_accepted"]),
        "is_active": bool(data["is_active"]),
        "notes": optional_str(data.get("notes")),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _map_financial_requirement(row: Mapping[str, Any]) -> dict[str, Any]:
    data = coerce_row(row)
    sponsor_types = parse_jsonb_string_array(
        data.get("accepted_sponsor_types"),
        field_name="accepted_sponsor_types",
    )
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "country_id": optional_uuid_to_str(data.get("country_id")),
        "university_id": optional_uuid_to_str(data.get("university_id")),
        "program_id": optional_uuid_to_str(data.get("program_id")),
        "requirement_type": data["requirement_type"],
        "minimum_amount": _decimal_to_str(data.get("minimum_amount")),
        "currency": optional_str(data.get("currency")),
        "funds_holding_period_days": (
            int(data["funds_holding_period_days"])
            if data.get("funds_holding_period_days") is not None
            else None
        ),
        "accepted_sponsor_types": list(sponsor_types),
        "bank_statement_required": bool(data["bank_statement_required"]),
        "sponsor_required": bool(data["sponsor_required"]),
        "is_active": bool(data["is_active"]),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _map_scholarship(row: Mapping[str, Any]) -> dict[str, Any]:
    data = coerce_row(row)
    return {
        "id": uuid_to_str(data["id"]),
        "tenant_id": data["tenant_id"],
        "program_id": optional_uuid_to_str(data.get("program_id")),
        "university_id": optional_uuid_to_str(data.get("university_id")),
        "country_id": optional_uuid_to_str(data.get("country_id")),
        "scholarship_name": data["scholarship_name"],
        "description": optional_str(data.get("description")),
        "eligibility_criteria": optional_str(data.get("eligibility_criteria")),
        "amount": _decimal_to_str(data.get("amount")),
        "currency": optional_str(data.get("currency")),
        "deadline": data.get("deadline"),
        "is_active": bool(data["is_active"]),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _wrap_db_error(exc: BaseException) -> BaseException:
    if isinstance(exc, UniqueViolation):
        return StructuredKnowledgeConflictError(
            "A record with the same unique key already exists for this tenant."
        )
    if isinstance(exc, ForeignKeyViolation):
        return StructuredKnowledgeConflictError(
            "Referenced parent record was not found for this tenant."
        )
    return exc


class StructuredKnowledgeRepository:
    """CRUD access to tenant structured knowledge catalog tables."""

    # --- Countries ---

    async def list_countries(self, tenant_id: str) -> list[dict[str, Any]]:
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, tenant_id, country_code, country_name, is_active, is_featured,
                           display_order, created_at, updated_at
                    FROM tenant_knowledge_countries
                    WHERE tenant_id = %s
                    ORDER BY display_order ASC, country_name ASC
                    """,
                    (tenant_id,),
                )
                rows = await cur.fetchall()
        return [_map_country(row) for row in rows]

    async def get_country(self, tenant_id: str, country_id: str) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT id, tenant_id, country_code, country_name, is_active, is_featured,
                   display_order, created_at, updated_at
            FROM tenant_knowledge_countries
            WHERE tenant_id = %s AND id = %s
            """,
            (tenant_id, str_to_uuid(country_id)),
            entity="country",
        )
        return _map_country(row)

    async def create_country(
        self,
        tenant_id: str,
        *,
        country_code: str,
        country_name: str,
        is_active: bool = True,
        is_featured: bool = False,
        display_order: int = 0,
    ) -> dict[str, Any]:
        row_id = uuid4()
        now = _now_utc()
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        INSERT INTO tenant_knowledge_countries (
                            id, tenant_id, country_code, country_name, is_active, is_featured,
                            display_order, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id, tenant_id, country_code, country_name, is_active, is_featured,
                                  display_order, created_at, updated_at
                        """,
                        (
                            row_id,
                            tenant_id,
                            country_code.upper(),
                            country_name.strip(),
                            is_active,
                            is_featured,
                            display_order,
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc
        return _map_country(row)

    async def update_country(
        self,
        tenant_id: str,
        country_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        allowed = {
            "country_code",
            "country_name",
            "is_active",
            "is_featured",
            "display_order",
        }
        fields = {key: value for key, value in updates.items() if key in allowed}
        if not fields:
            return await self.get_country(tenant_id, country_id)

        if "country_code" in fields and fields["country_code"] is not None:
            fields["country_code"] = str(fields["country_code"]).upper()

        set_clause = ", ".join(f"{column} = %s" for column in fields)
        params: list[Any] = list(fields.values())
        params.extend([_now_utc(), tenant_id, str_to_uuid(country_id)])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        UPDATE tenant_knowledge_countries
                        SET {set_clause}, updated_at = %s
                        WHERE tenant_id = %s AND id = %s
                        RETURNING id, tenant_id, country_code, country_name, is_active, is_featured,
                                  display_order, created_at, updated_at
                        """,
                        params,
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc

        if row is None:
            raise StructuredKnowledgeNotFoundError("country not found")
        return _map_country(row)

    async def delete_country(self, tenant_id: str, country_id: str) -> None:
        await self._delete_row(
            tenant_id,
            "DELETE FROM tenant_knowledge_countries WHERE tenant_id = %s AND id = %s",
            (tenant_id, str_to_uuid(country_id)),
            entity="country",
        )

    # --- Universities ---

    async def list_universities(
        self,
        tenant_id: str,
        country_id: str,
    ) -> list[dict[str, Any]]:
        await self.get_country(tenant_id, country_id)
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, tenant_id, country_id, university_name, city, ranking, is_active,
                           created_at, updated_at
                    FROM tenant_knowledge_universities
                    WHERE tenant_id = %s AND country_id = %s
                    ORDER BY university_name ASC
                    """,
                    (tenant_id, str_to_uuid(country_id)),
                )
                rows = await cur.fetchall()
        return [_map_university(row) for row in rows]

    async def get_university(self, tenant_id: str, university_id: str) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT id, tenant_id, country_id, university_name, city, ranking, is_active,
                   created_at, updated_at
            FROM tenant_knowledge_universities
            WHERE tenant_id = %s AND id = %s
            """,
            (tenant_id, str_to_uuid(university_id)),
            entity="university",
        )
        return _map_university(row)

    async def create_university(
        self,
        tenant_id: str,
        country_id: str,
        *,
        university_name: str,
        city: Optional[str] = None,
        ranking: Optional[int] = None,
        is_active: bool = True,
    ) -> dict[str, Any]:
        await self.get_country(tenant_id, country_id)
        row_id = uuid4()
        now = _now_utc()
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        INSERT INTO tenant_knowledge_universities (
                            id, tenant_id, country_id, university_name, city, ranking, is_active,
                            created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id, tenant_id, country_id, university_name, city, ranking, is_active,
                                  created_at, updated_at
                        """,
                        (
                            row_id,
                            tenant_id,
                            str_to_uuid(country_id),
                            university_name.strip(),
                            city.strip() if city else None,
                            ranking,
                            is_active,
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc
        return _map_university(row)

    async def update_university(
        self,
        tenant_id: str,
        university_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        allowed = {"university_name", "city", "ranking", "is_active", "country_id"}
        fields = {key: value for key, value in updates.items() if key in allowed}
        if not fields:
            return await self.get_university(tenant_id, university_id)

        if "country_id" in fields and fields["country_id"] is not None:
            fields["country_id"] = str_to_uuid(str(fields["country_id"]))

        set_clause = ", ".join(f"{column} = %s" for column in fields)
        params: list[Any] = list(fields.values())
        params.extend([_now_utc(), tenant_id, str_to_uuid(university_id)])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        UPDATE tenant_knowledge_universities
                        SET {set_clause}, updated_at = %s
                        WHERE tenant_id = %s AND id = %s
                        RETURNING id, tenant_id, country_id, university_name, city, ranking, is_active,
                                  created_at, updated_at
                        """,
                        params,
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc

        if row is None:
            raise StructuredKnowledgeNotFoundError("university not found")
        return _map_university(row)

    async def delete_university(self, tenant_id: str, university_id: str) -> None:
        await self._delete_row(
            tenant_id,
            "DELETE FROM tenant_knowledge_universities WHERE tenant_id = %s AND id = %s",
            (tenant_id, str_to_uuid(university_id)),
            entity="university",
        )

    # --- Programs ---

    async def list_programs(
        self,
        tenant_id: str,
        university_id: str,
    ) -> list[dict[str, Any]]:
        await self.get_university(tenant_id, university_id)
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, tenant_id, university_id, program_name, degree_level, field_of_study,
                           duration, study_mode, is_active, created_at, updated_at
                    FROM tenant_knowledge_programs
                    WHERE tenant_id = %s AND university_id = %s
                    ORDER BY program_name ASC
                    """,
                    (tenant_id, str_to_uuid(university_id)),
                )
                rows = await cur.fetchall()
        return [_map_program(row) for row in rows]

    async def get_program(self, tenant_id: str, program_id: str) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT id, tenant_id, university_id, program_name, degree_level, field_of_study,
                   duration, study_mode, is_active, created_at, updated_at
            FROM tenant_knowledge_programs
            WHERE tenant_id = %s AND id = %s
            """,
            (tenant_id, str_to_uuid(program_id)),
            entity="program",
        )
        return _map_program(row)

    async def create_program(
        self,
        tenant_id: str,
        university_id: str,
        *,
        program_name: str,
        degree_level: Optional[str] = None,
        field_of_study: Optional[str] = None,
        duration: Optional[str] = None,
        study_mode: Optional[str] = None,
        is_active: bool = True,
    ) -> dict[str, Any]:
        await self.get_university(tenant_id, university_id)
        row_id = uuid4()
        now = _now_utc()
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        INSERT INTO tenant_knowledge_programs (
                            id, tenant_id, university_id, program_name, degree_level, field_of_study,
                            duration, study_mode, is_active, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id, tenant_id, university_id, program_name, degree_level, field_of_study,
                                  duration, study_mode, is_active, created_at, updated_at
                        """,
                        (
                            row_id,
                            tenant_id,
                            str_to_uuid(university_id),
                            program_name.strip(),
                            degree_level,
                            field_of_study,
                            duration,
                            study_mode,
                            is_active,
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc
        return _map_program(row)

    async def update_program(
        self,
        tenant_id: str,
        program_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        allowed = {
            "program_name",
            "degree_level",
            "field_of_study",
            "duration",
            "study_mode",
            "is_active",
            "university_id",
        }
        fields = {key: value for key, value in updates.items() if key in allowed}
        if not fields:
            return await self.get_program(tenant_id, program_id)

        if "university_id" in fields and fields["university_id"] is not None:
            fields["university_id"] = str_to_uuid(str(fields["university_id"]))

        set_clause = ", ".join(f"{column} = %s" for column in fields)
        params: list[Any] = list(fields.values())
        params.extend([_now_utc(), tenant_id, str_to_uuid(program_id)])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        UPDATE tenant_knowledge_programs
                        SET {set_clause}, updated_at = %s
                        WHERE tenant_id = %s AND id = %s
                        RETURNING id, tenant_id, university_id, program_name, degree_level, field_of_study,
                                  duration, study_mode, is_active, created_at, updated_at
                        """,
                        params,
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc

        if row is None:
            raise StructuredKnowledgeNotFoundError("program not found")
        return _map_program(row)

    async def delete_program(self, tenant_id: str, program_id: str) -> None:
        await self._delete_row(
            tenant_id,
            "DELETE FROM tenant_knowledge_programs WHERE tenant_id = %s AND id = %s",
            (tenant_id, str_to_uuid(program_id)),
            entity="program",
        )

    # --- Program intakes ---

    async def list_program_intakes(
        self,
        tenant_id: str,
        program_id: str,
    ) -> list[dict[str, Any]]:
        await self.get_program(tenant_id, program_id)
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, tenant_id, program_id, intake_name, intake_year, application_open_date,
                           application_deadline, course_start_date, is_open, is_active,
                           created_at, updated_at
                    FROM program_intakes
                    WHERE tenant_id = %s AND program_id = %s
                    ORDER BY intake_year DESC NULLS LAST, intake_name ASC
                    """,
                    (tenant_id, str_to_uuid(program_id)),
                )
                rows = await cur.fetchall()
        return [_map_intake(row) for row in rows]

    async def get_program_intake(self, tenant_id: str, intake_id: str) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT id, tenant_id, program_id, intake_name, intake_year, application_open_date,
                   application_deadline, course_start_date, is_open, is_active,
                   created_at, updated_at
            FROM program_intakes
            WHERE tenant_id = %s AND id = %s
            """,
            (tenant_id, str_to_uuid(intake_id)),
            entity="program intake",
        )
        return _map_intake(row)

    async def create_program_intake(
        self,
        tenant_id: str,
        program_id: str,
        *,
        intake_name: str,
        intake_year: Optional[int] = None,
        application_open_date: Optional[date] = None,
        application_deadline: Optional[date] = None,
        course_start_date: Optional[date] = None,
        is_open: bool = True,
        is_active: bool = True,
    ) -> dict[str, Any]:
        await self.get_program(tenant_id, program_id)
        row_id = uuid4()
        now = _now_utc()
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        INSERT INTO program_intakes (
                            id, tenant_id, program_id, intake_name, intake_year,
                            application_open_date, application_deadline, course_start_date,
                            is_open, is_active, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id, tenant_id, program_id, intake_name, intake_year,
                                  application_open_date, application_deadline, course_start_date,
                                  is_open, is_active, created_at, updated_at
                        """,
                        (
                            row_id,
                            tenant_id,
                            str_to_uuid(program_id),
                            intake_name.strip(),
                            intake_year,
                            application_open_date,
                            application_deadline,
                            course_start_date,
                            is_open,
                            is_active,
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc
        return _map_intake(row)

    async def update_program_intake(
        self,
        tenant_id: str,
        intake_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        allowed = {
            "intake_name",
            "intake_year",
            "application_open_date",
            "application_deadline",
            "course_start_date",
            "is_open",
            "is_active",
            "program_id",
        }
        fields = {key: value for key, value in updates.items() if key in allowed}
        if not fields:
            return await self.get_program_intake(tenant_id, intake_id)

        if "program_id" in fields and fields["program_id"] is not None:
            fields["program_id"] = str_to_uuid(str(fields["program_id"]))

        set_clause = ", ".join(f"{column} = %s" for column in fields)
        params: list[Any] = list(fields.values())
        params.extend([_now_utc(), tenant_id, str_to_uuid(intake_id)])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        UPDATE program_intakes
                        SET {set_clause}, updated_at = %s
                        WHERE tenant_id = %s AND id = %s
                        RETURNING id, tenant_id, program_id, intake_name, intake_year,
                                  application_open_date, application_deadline, course_start_date,
                                  is_open, is_active, created_at, updated_at
                        """,
                        params,
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc

        if row is None:
            raise StructuredKnowledgeNotFoundError("program intake not found")
        return _map_intake(row)

    async def delete_program_intake(self, tenant_id: str, intake_id: str) -> None:
        await self._delete_row(
            tenant_id,
            "DELETE FROM program_intakes WHERE tenant_id = %s AND id = %s",
            (tenant_id, str_to_uuid(intake_id)),
            entity="program intake",
        )

    # --- Program fees ---

    async def list_program_fees(
        self,
        tenant_id: str,
        program_id: str,
    ) -> list[dict[str, Any]]:
        await self.get_program(tenant_id, program_id)
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, tenant_id, program_id, fee_type, amount, currency, period,
                           academic_year, is_active, created_at, updated_at
                    FROM program_fees
                    WHERE tenant_id = %s AND program_id = %s
                    ORDER BY fee_type ASC, academic_year ASC NULLS LAST
                    """,
                    (tenant_id, str_to_uuid(program_id)),
                )
                rows = await cur.fetchall()
        return [_map_fee(row) for row in rows]

    async def get_program_fee(self, tenant_id: str, fee_id: str) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT id, tenant_id, program_id, fee_type, amount, currency, period,
                   academic_year, is_active, created_at, updated_at
            FROM program_fees
            WHERE tenant_id = %s AND id = %s
            """,
            (tenant_id, str_to_uuid(fee_id)),
            entity="program fee",
        )
        return _map_fee(row)

    async def create_program_fee(
        self,
        tenant_id: str,
        program_id: str,
        *,
        fee_type: str,
        amount: Decimal,
        currency: str,
        period: Optional[str] = None,
        academic_year: Optional[str] = None,
        is_active: bool = True,
    ) -> dict[str, Any]:
        await self.get_program(tenant_id, program_id)
        row_id = uuid4()
        now = _now_utc()
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        INSERT INTO program_fees (
                            id, tenant_id, program_id, fee_type, amount, currency, period,
                            academic_year, is_active, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id, tenant_id, program_id, fee_type, amount, currency, period,
                                  academic_year, is_active, created_at, updated_at
                        """,
                        (
                            row_id,
                            tenant_id,
                            str_to_uuid(program_id),
                            fee_type.strip(),
                            amount,
                            currency.upper(),
                            period,
                            academic_year,
                            is_active,
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc
        return _map_fee(row)

    async def update_program_fee(
        self,
        tenant_id: str,
        fee_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        allowed = {
            "fee_type",
            "amount",
            "currency",
            "period",
            "academic_year",
            "is_active",
            "program_id",
        }
        fields = {key: value for key, value in updates.items() if key in allowed}
        if not fields:
            return await self.get_program_fee(tenant_id, fee_id)

        if "program_id" in fields and fields["program_id"] is not None:
            fields["program_id"] = str_to_uuid(str(fields["program_id"]))
        if "currency" in fields and fields["currency"] is not None:
            fields["currency"] = str(fields["currency"]).upper()

        set_clause = ", ".join(f"{column} = %s" for column in fields)
        params: list[Any] = list(fields.values())
        params.extend([_now_utc(), tenant_id, str_to_uuid(fee_id)])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        UPDATE program_fees
                        SET {set_clause}, updated_at = %s
                        WHERE tenant_id = %s AND id = %s
                        RETURNING id, tenant_id, program_id, fee_type, amount, currency, period,
                                  academic_year, is_active, created_at, updated_at
                        """,
                        params,
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc

        if row is None:
            raise StructuredKnowledgeNotFoundError("program fee not found")
        return _map_fee(row)

    async def delete_program_fee(self, tenant_id: str, fee_id: str) -> None:
        await self._delete_row(
            tenant_id,
            "DELETE FROM program_fees WHERE tenant_id = %s AND id = %s",
            (tenant_id, str_to_uuid(fee_id)),
            entity="program fee",
        )

    # --- Program scholarships ---

    async def list_program_scholarships(
        self,
        tenant_id: str,
        *,
        program_id: Optional[str] = None,
        country_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        clauses = ["tenant_id = %s"]
        params: list[Any] = [tenant_id]

        if program_id is not None:
            await self.get_program(tenant_id, program_id)
            clauses.append("program_id = %s")
            params.append(str_to_uuid(program_id))
        elif country_id is not None:
            await self.get_country(tenant_id, country_id)
            clauses.append("country_id = %s")
            params.append(str_to_uuid(country_id))

        where_sql = " AND ".join(clauses)
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"""
                    SELECT id, tenant_id, program_id, university_id, country_id, scholarship_name,
                           description, eligibility_criteria, amount, currency, deadline, is_active,
                           created_at, updated_at
                    FROM program_scholarships
                    WHERE {where_sql}
                    ORDER BY scholarship_name ASC
                    """,
                    tuple(params),
                )
                rows = await cur.fetchall()
        return [_map_scholarship(row) for row in rows]

    async def get_program_scholarship(
        self,
        tenant_id: str,
        scholarship_id: str,
    ) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            """
            SELECT id, tenant_id, program_id, university_id, country_id, scholarship_name,
                   description, eligibility_criteria, amount, currency, deadline, is_active,
                   created_at, updated_at
            FROM program_scholarships
            WHERE tenant_id = %s AND id = %s
            """,
            (tenant_id, str_to_uuid(scholarship_id)),
            entity="scholarship",
        )
        return _map_scholarship(row)

    async def create_program_scholarship(
        self,
        tenant_id: str,
        *,
        scholarship_name: str,
        program_id: Optional[str] = None,
        university_id: Optional[str] = None,
        country_id: Optional[str] = None,
        description: Optional[str] = None,
        eligibility_criteria: Optional[str] = None,
        amount: Optional[Decimal] = None,
        currency: Optional[str] = None,
        deadline: Optional[date] = None,
        is_active: bool = True,
    ) -> dict[str, Any]:
        resolved_program_id = program_id
        resolved_university_id = university_id
        resolved_country_id = country_id

        if resolved_program_id is not None:
            program = await self.get_program(tenant_id, resolved_program_id)
            resolved_university_id = resolved_university_id or program["university_id"]
            if resolved_university_id:
                university = await self.get_university(tenant_id, resolved_university_id)
                resolved_country_id = resolved_country_id or university["country_id"]
        elif resolved_university_id is not None:
            university = await self.get_university(tenant_id, resolved_university_id)
            resolved_country_id = resolved_country_id or university["country_id"]
        elif resolved_country_id is not None:
            await self.get_country(tenant_id, resolved_country_id)

        row_id = uuid4()
        now = _now_utc()
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        INSERT INTO program_scholarships (
                            id, tenant_id, program_id, university_id, country_id, scholarship_name,
                            description, eligibility_criteria, amount, currency, deadline, is_active,
                            created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id, tenant_id, program_id, university_id, country_id, scholarship_name,
                                  description, eligibility_criteria, amount, currency, deadline, is_active,
                                  created_at, updated_at
                        """,
                        (
                            row_id,
                            tenant_id,
                            str_to_uuid(resolved_program_id) if resolved_program_id else None,
                            str_to_uuid(resolved_university_id) if resolved_university_id else None,
                            str_to_uuid(resolved_country_id) if resolved_country_id else None,
                            scholarship_name.strip(),
                            description,
                            eligibility_criteria,
                            amount,
                            currency.upper() if currency else None,
                            deadline,
                            is_active,
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc
        return _map_scholarship(row)

    async def update_program_scholarship(
        self,
        tenant_id: str,
        scholarship_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        allowed = {
            "program_id",
            "university_id",
            "country_id",
            "scholarship_name",
            "description",
            "eligibility_criteria",
            "amount",
            "currency",
            "deadline",
            "is_active",
        }
        fields = {key: value for key, value in updates.items() if key in allowed}
        if not fields:
            return await self.get_program_scholarship(tenant_id, scholarship_id)

        for uuid_field in ("program_id", "university_id", "country_id"):
            if uuid_field in fields:
                value = fields[uuid_field]
                fields[uuid_field] = str_to_uuid(str(value)) if value is not None else None

        if "currency" in fields and fields["currency"] is not None:
            fields["currency"] = str(fields["currency"]).upper()

        set_clause = ", ".join(f"{column} = %s" for column in fields)
        params: list[Any] = list(fields.values())
        params.extend([_now_utc(), tenant_id, str_to_uuid(scholarship_id)])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        UPDATE program_scholarships
                        SET {set_clause}, updated_at = %s
                        WHERE tenant_id = %s AND id = %s
                        RETURNING id, tenant_id, program_id, university_id, country_id, scholarship_name,
                                  description, eligibility_criteria, amount, currency, deadline, is_active,
                                  created_at, updated_at
                        """,
                        params,
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc

        if row is None:
            raise StructuredKnowledgeNotFoundError("scholarship not found")
        return _map_scholarship(row)

    async def delete_program_scholarship(self, tenant_id: str, scholarship_id: str) -> None:
        await self._delete_row(
            tenant_id,
            "DELETE FROM program_scholarships WHERE tenant_id = %s AND id = %s",
            (tenant_id, str_to_uuid(scholarship_id)),
            entity="scholarship",
        )

    # --- Program eligibility ---

    _PROGRAM_ELIGIBILITY_COLUMNS = """
        id, tenant_id, program_id, minimum_qualification_level, minimum_percentage, minimum_cgpa,
        required_major, accepted_majors, minimum_english_score, work_experience_required,
        minimum_work_experience_years, backlogs_allowed, maximum_backlogs, study_gap_allowed,
        maximum_study_gap_years, is_active, notes, created_at, updated_at
    """

    async def get_program_eligibility(
        self,
        tenant_id: str,
        program_id: str,
    ) -> dict[str, Any]:
        await self.get_program(tenant_id, program_id)
        row = await self._fetch_one(
            tenant_id,
            f"""
            SELECT {self._PROGRAM_ELIGIBILITY_COLUMNS}
            FROM program_eligibility_requirements
            WHERE tenant_id = %s AND program_id = %s
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            (tenant_id, str_to_uuid(program_id)),
            entity="program eligibility",
        )
        return _map_program_eligibility(row)

    async def upsert_program_eligibility(
        self,
        tenant_id: str,
        program_id: str,
        *,
        minimum_qualification_level: Optional[str] = None,
        minimum_percentage: Optional[Decimal] = None,
        minimum_cgpa: Optional[Decimal] = None,
        required_major: Optional[str] = None,
        accepted_majors: Optional[list[str]] = None,
        minimum_english_score: Optional[Decimal] = None,
        work_experience_required: bool = False,
        minimum_work_experience_years: Optional[int] = None,
        backlogs_allowed: bool = False,
        maximum_backlogs: Optional[int] = None,
        study_gap_allowed: bool = False,
        maximum_study_gap_years: Optional[int] = None,
        is_active: bool = True,
        notes: Optional[str] = None,
    ) -> dict[str, Any]:
        await self.get_program(tenant_id, program_id)
        program_uuid = str_to_uuid(program_id)
        now = _now_utc()
        majors_json = Json(accepted_majors or [])

        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id
                    FROM program_eligibility_requirements
                    WHERE tenant_id = %s AND program_id = %s
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """,
                    (tenant_id, program_uuid),
                )
                existing = await cur.fetchone()

                if existing is not None:
                    row_id = existing["id"]
                    try:
                        await cur.execute(
                            f"""
                            UPDATE program_eligibility_requirements
                            SET minimum_qualification_level = %s,
                                minimum_percentage = %s,
                                minimum_cgpa = %s,
                                required_major = %s,
                                accepted_majors = %s,
                                minimum_english_score = %s,
                                work_experience_required = %s,
                                minimum_work_experience_years = %s,
                                backlogs_allowed = %s,
                                maximum_backlogs = %s,
                                study_gap_allowed = %s,
                                maximum_study_gap_years = %s,
                                is_active = %s,
                                notes = %s,
                                updated_at = %s
                            WHERE tenant_id = %s AND id = %s
                            RETURNING {self._PROGRAM_ELIGIBILITY_COLUMNS}
                            """,
                            (
                                optional_str(minimum_qualification_level),
                                minimum_percentage,
                                minimum_cgpa,
                                optional_str(required_major),
                                majors_json,
                                minimum_english_score,
                                work_experience_required,
                                minimum_work_experience_years,
                                backlogs_allowed,
                                maximum_backlogs,
                                study_gap_allowed,
                                maximum_study_gap_years,
                                is_active,
                                optional_str(notes),
                                now,
                                tenant_id,
                                row_id,
                            ),
                        )
                        row = await cur.fetchone()
                    except (UniqueViolation, ForeignKeyViolation) as exc:
                        raise _wrap_db_error(exc) from exc
                else:
                    row_id = uuid4()
                    try:
                        await cur.execute(
                            f"""
                            INSERT INTO program_eligibility_requirements (
                                id, tenant_id, program_id, minimum_qualification_level, minimum_percentage,
                                minimum_cgpa, required_major, accepted_majors, minimum_english_score,
                                work_experience_required, minimum_work_experience_years, backlogs_allowed,
                                maximum_backlogs, study_gap_allowed, maximum_study_gap_years,
                                is_active, notes, created_at, updated_at
                            )
                            VALUES (
                                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                            )
                            RETURNING {self._PROGRAM_ELIGIBILITY_COLUMNS}
                            """,
                            (
                                row_id,
                                tenant_id,
                                program_uuid,
                                optional_str(minimum_qualification_level),
                                minimum_percentage,
                                minimum_cgpa,
                                optional_str(required_major),
                                majors_json,
                                minimum_english_score,
                                work_experience_required,
                                minimum_work_experience_years,
                                backlogs_allowed,
                                maximum_backlogs,
                                study_gap_allowed,
                                maximum_study_gap_years,
                                is_active,
                                optional_str(notes),
                                now,
                                now,
                            ),
                        )
                        row = await cur.fetchone()
                    except (UniqueViolation, ForeignKeyViolation) as exc:
                        raise _wrap_db_error(exc) from exc

        return _map_program_eligibility(row)

    async def delete_program_eligibility(self, tenant_id: str, program_id: str) -> None:
        await self.get_program(tenant_id, program_id)
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    DELETE FROM program_eligibility_requirements
                    WHERE tenant_id = %s AND program_id = %s
                    RETURNING id
                    """,
                    (tenant_id, str_to_uuid(program_id)),
                )
                row = await cur.fetchone()
        if row is None:
            raise StructuredKnowledgeNotFoundError("program eligibility not found")

    # --- English test requirements ---

    _ENGLISH_TEST_COLUMNS = """
        id, tenant_id, country_id, university_id, program_id, test_type, overall_score,
        listening_score, reading_score, writing_score, speaking_score, minimum_score,
        maximum_age_months, is_accepted, is_active, notes, created_at, updated_at
    """

    async def list_english_test_requirements(
        self,
        tenant_id: str,
        program_id: str,
    ) -> list[dict[str, Any]]:
        await self.get_program(tenant_id, program_id)
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"""
                    SELECT {self._ENGLISH_TEST_COLUMNS}
                    FROM english_test_requirements
                    WHERE tenant_id = %s AND program_id = %s
                    ORDER BY test_type ASC, updated_at DESC
                    """,
                    (tenant_id, str_to_uuid(program_id)),
                )
                rows = await cur.fetchall()
        return [_map_english_test(row) for row in rows]

    async def get_english_test_requirement(
        self,
        tenant_id: str,
        english_test_id: str,
    ) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            f"""
            SELECT {self._ENGLISH_TEST_COLUMNS}
            FROM english_test_requirements
            WHERE tenant_id = %s AND id = %s
            """,
            (tenant_id, str_to_uuid(english_test_id)),
            entity="english test requirement",
        )
        return _map_english_test(row)

    async def create_english_test_requirement(
        self,
        tenant_id: str,
        program_id: str,
        *,
        test_type: str,
        overall_score: Optional[Decimal] = None,
        listening_score: Optional[Decimal] = None,
        reading_score: Optional[Decimal] = None,
        writing_score: Optional[Decimal] = None,
        speaking_score: Optional[Decimal] = None,
        minimum_score: Optional[Decimal] = None,
        maximum_age_months: Optional[int] = None,
        is_accepted: bool = True,
        is_active: bool = True,
        notes: Optional[str] = None,
    ) -> dict[str, Any]:
        await self.get_program(tenant_id, program_id)
        row_id = uuid4()
        now = _now_utc()
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        INSERT INTO english_test_requirements (
                            id, tenant_id, country_id, university_id, program_id, test_type,
                            overall_score, listening_score, reading_score, writing_score,
                            speaking_score, minimum_score, maximum_age_months, is_accepted,
                            is_active, notes, created_at, updated_at
                        )
                        VALUES (
                            %s, %s, NULL, NULL, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                        )
                        RETURNING {self._ENGLISH_TEST_COLUMNS}
                        """,
                        (
                            row_id,
                            tenant_id,
                            str_to_uuid(program_id),
                            test_type.strip(),
                            overall_score,
                            listening_score,
                            reading_score,
                            writing_score,
                            speaking_score,
                            minimum_score,
                            maximum_age_months,
                            is_accepted,
                            is_active,
                            optional_str(notes),
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc
        return _map_english_test(row)

    async def update_english_test_requirement(
        self,
        tenant_id: str,
        english_test_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        allowed = {
            "test_type",
            "overall_score",
            "listening_score",
            "reading_score",
            "writing_score",
            "speaking_score",
            "minimum_score",
            "maximum_age_months",
            "is_accepted",
            "is_active",
            "notes",
            "program_id",
            "country_id",
            "university_id",
        }
        fields = {key: value for key, value in updates.items() if key in allowed}
        if not fields:
            return await self.get_english_test_requirement(tenant_id, english_test_id)

        for uuid_field in ("program_id", "country_id", "university_id"):
            if uuid_field in fields:
                fields[uuid_field] = (
                    str_to_uuid(str(fields[uuid_field])) if fields[uuid_field] is not None else None
                )

        set_clause = ", ".join(f"{column} = %s" for column in fields)
        params: list[Any] = list(fields.values())
        params.extend([_now_utc(), tenant_id, str_to_uuid(english_test_id)])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        UPDATE english_test_requirements
                        SET {set_clause}, updated_at = %s
                        WHERE tenant_id = %s AND id = %s
                        RETURNING {self._ENGLISH_TEST_COLUMNS}
                        """,
                        params,
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc

        if row is None:
            raise StructuredKnowledgeNotFoundError("english test requirement not found")
        return _map_english_test(row)

    async def delete_english_test_requirement(
        self,
        tenant_id: str,
        english_test_id: str,
    ) -> None:
        await self._delete_row(
            tenant_id,
            "DELETE FROM english_test_requirements WHERE tenant_id = %s AND id = %s",
            (tenant_id, str_to_uuid(english_test_id)),
            entity="english test requirement",
        )

    # --- Financial requirements ---

    _FINANCIAL_REQUIREMENT_COLUMNS = """
        id, tenant_id, country_id, university_id, program_id, requirement_type, minimum_amount,
        currency, funds_holding_period_days, accepted_sponsor_types, bank_statement_required,
        sponsor_required, is_active, created_at, updated_at
    """

    async def list_financial_requirements(
        self,
        tenant_id: str,
        program_id: str,
    ) -> list[dict[str, Any]]:
        await self.get_program(tenant_id, program_id)
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"""
                    SELECT {self._FINANCIAL_REQUIREMENT_COLUMNS}
                    FROM financial_requirements
                    WHERE tenant_id = %s AND program_id = %s
                    ORDER BY requirement_type ASC, updated_at DESC
                    """,
                    (tenant_id, str_to_uuid(program_id)),
                )
                rows = await cur.fetchall()
        return [_map_financial_requirement(row) for row in rows]

    async def get_financial_requirement(
        self,
        tenant_id: str,
        financial_requirement_id: str,
    ) -> dict[str, Any]:
        row = await self._fetch_one(
            tenant_id,
            f"""
            SELECT {self._FINANCIAL_REQUIREMENT_COLUMNS}
            FROM financial_requirements
            WHERE tenant_id = %s AND id = %s
            """,
            (tenant_id, str_to_uuid(financial_requirement_id)),
            entity="financial requirement",
        )
        return _map_financial_requirement(row)

    async def create_financial_requirement(
        self,
        tenant_id: str,
        program_id: str,
        *,
        requirement_type: str,
        minimum_amount: Optional[Decimal] = None,
        currency: Optional[str] = None,
        funds_holding_period_days: Optional[int] = None,
        accepted_sponsor_types: Optional[list[str]] = None,
        bank_statement_required: bool = False,
        sponsor_required: bool = False,
        is_active: bool = True,
    ) -> dict[str, Any]:
        await self.get_program(tenant_id, program_id)
        row_id = uuid4()
        now = _now_utc()
        sponsor_types_json = Json(accepted_sponsor_types or [])
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        INSERT INTO financial_requirements (
                            id, tenant_id, country_id, university_id, program_id, requirement_type,
                            minimum_amount, currency, funds_holding_period_days, accepted_sponsor_types,
                            bank_statement_required, sponsor_required, is_active, created_at, updated_at
                        )
                        VALUES (
                            %s, %s, NULL, NULL, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                        )
                        RETURNING {self._FINANCIAL_REQUIREMENT_COLUMNS}
                        """,
                        (
                            row_id,
                            tenant_id,
                            str_to_uuid(program_id),
                            requirement_type.strip(),
                            minimum_amount,
                            optional_str(currency),
                            funds_holding_period_days,
                            sponsor_types_json,
                            bank_statement_required,
                            sponsor_required,
                            is_active,
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc
        return _map_financial_requirement(row)

    async def update_financial_requirement(
        self,
        tenant_id: str,
        financial_requirement_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        allowed = {
            "requirement_type",
            "minimum_amount",
            "currency",
            "funds_holding_period_days",
            "accepted_sponsor_types",
            "bank_statement_required",
            "sponsor_required",
            "is_active",
            "program_id",
            "country_id",
            "university_id",
        }
        fields = {key: value for key, value in updates.items() if key in allowed}
        if not fields:
            return await self.get_financial_requirement(tenant_id, financial_requirement_id)

        if "accepted_sponsor_types" in fields and fields["accepted_sponsor_types"] is not None:
            fields["accepted_sponsor_types"] = Json(fields["accepted_sponsor_types"])

        for uuid_field in ("program_id", "country_id", "university_id"):
            if uuid_field in fields:
                fields[uuid_field] = (
                    str_to_uuid(str(fields[uuid_field])) if fields[uuid_field] is not None else None
                )

        set_clause = ", ".join(f"{column} = %s" for column in fields)
        params: list[Any] = list(fields.values())
        params.extend([_now_utc(), tenant_id, str_to_uuid(financial_requirement_id)])

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        UPDATE financial_requirements
                        SET {set_clause}, updated_at = %s
                        WHERE tenant_id = %s AND id = %s
                        RETURNING {self._FINANCIAL_REQUIREMENT_COLUMNS}
                        """,
                        params,
                    )
                    row = await cur.fetchone()
        except (UniqueViolation, ForeignKeyViolation) as exc:
            raise _wrap_db_error(exc) from exc

        if row is None:
            raise StructuredKnowledgeNotFoundError("financial requirement not found")
        return _map_financial_requirement(row)

    async def delete_financial_requirement(
        self,
        tenant_id: str,
        financial_requirement_id: str,
    ) -> None:
        await self._delete_row(
            tenant_id,
            "DELETE FROM financial_requirements WHERE tenant_id = %s AND id = %s",
            (tenant_id, str_to_uuid(financial_requirement_id)),
            entity="financial requirement",
        )

    # --- helpers ---

    async def _fetch_one(
        self,
        tenant_id: str,
        query: str,
        params: Sequence[Any],
        *,
        entity: str,
    ) -> Mapping[str, Any]:
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params)
                row = await cur.fetchone()
        if row is None:
            raise StructuredKnowledgeNotFoundError(f"{entity} not found")
        return coerce_row(row)

    async def _delete_row(
        self,
        tenant_id: str,
        query: str,
        params: Sequence[Any],
        *,
        entity: str,
    ) -> None:
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"{query} RETURNING id",
                    params,
                )
                row = await cur.fetchone()
        if row is None:
            raise StructuredKnowledgeNotFoundError(f"{entity} not found")


_repository: Optional[StructuredKnowledgeRepository] = None


def get_structured_knowledge_repository() -> StructuredKnowledgeRepository:
    global _repository
    if _repository is None:
        _repository = StructuredKnowledgeRepository()
    return _repository

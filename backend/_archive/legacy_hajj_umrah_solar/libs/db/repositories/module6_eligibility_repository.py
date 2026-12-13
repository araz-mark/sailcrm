"""Tenant-scoped PostgreSQL read repository for Module 6 eligibility rules."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping, Optional, Sequence, Tuple

from backend.libs.db.connection import get_db_connection
from backend.libs.db.repositories.async_bridge import run_async_task
from backend.libs.db.repositories.row_primitives import (
    coerce_row,
    parse_jsonb_string_array,
    require_tenant_id,
    str_to_uuid,
    uuid_to_str,
)
from domain.candidate_profile_engine.candidate_field import CandidateField
from domain.eligibility_engine.eligibility_rules import (
    AcademicRequirement,
    ComparisonOperator,
    CountryEligibilityRule,
    EnglishRequirement,
    FinancialRequirement,
    ProgramEligibilityRule,
    RuleCondition,
    UniversityEligibilityRule,
)

_SELECT_COUNTRY_BY_ID = """
SELECT
    id,
    tenant_id,
    country_name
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
    university_name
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
    degree_level
FROM tenant_knowledge_programs
WHERE tenant_id = %s
  AND id = %s
LIMIT 1
"""

_SELECT_COUNTRY_ELIGIBILITY_REQUIREMENT = """
SELECT
    minimum_qualification_level,
    minimum_percentage,
    minimum_cgpa,
    maximum_study_gap_years,
    minimum_age,
    maximum_age,
    accepted_english_tests,
    minimum_english_score,
    financial_requirement_type,
    minimum_financial_amount,
    financial_currency,
    work_experience_required,
    minimum_work_experience_years
FROM country_eligibility_requirements
WHERE tenant_id = %s
  AND country_id = %s
  AND is_active = true
ORDER BY priority DESC, updated_at DESC
LIMIT 1
"""

_SELECT_UNIVERSITY_ELIGIBILITY_REQUIREMENT = """
SELECT
    minimum_qualification_level,
    minimum_percentage,
    minimum_cgpa,
    accepted_english_tests,
    minimum_english_score,
    work_experience_required,
    minimum_work_experience_years
FROM university_eligibility_requirements
WHERE tenant_id = %s
  AND university_id = %s
  AND is_active = true
ORDER BY updated_at DESC
LIMIT 1
"""

_SELECT_PROGRAM_ELIGIBILITY_REQUIREMENT = """
SELECT
    minimum_qualification_level,
    minimum_percentage,
    minimum_cgpa,
    required_major,
    accepted_majors,
    minimum_english_score,
    work_experience_required,
    minimum_work_experience_years,
    backlogs_allowed,
    maximum_backlogs,
    study_gap_allowed,
    maximum_study_gap_years
FROM program_eligibility_requirements
WHERE tenant_id = %s
  AND program_id = %s
  AND is_active = true
ORDER BY updated_at DESC
LIMIT 1
"""

_SELECT_ENGLISH_TESTS_BY_COUNTRY = """
SELECT
    test_type,
    overall_score,
    minimum_score,
    listening_score,
    reading_score,
    writing_score,
    speaking_score
FROM english_test_requirements
WHERE tenant_id = %s
  AND country_id = %s
  AND is_active = true
  AND is_accepted = true
ORDER BY test_type
"""

_SELECT_ENGLISH_TESTS_BY_UNIVERSITY = """
SELECT
    test_type,
    overall_score,
    minimum_score,
    listening_score,
    reading_score,
    writing_score,
    speaking_score
FROM english_test_requirements
WHERE tenant_id = %s
  AND university_id = %s
  AND is_active = true
  AND is_accepted = true
ORDER BY test_type
"""

_SELECT_ENGLISH_TESTS_BY_PROGRAM = """
SELECT
    test_type,
    overall_score,
    minimum_score,
    listening_score,
    reading_score,
    writing_score,
    speaking_score
FROM english_test_requirements
WHERE tenant_id = %s
  AND program_id = %s
  AND is_active = true
  AND is_accepted = true
ORDER BY test_type
"""

_SELECT_FINANCIAL_BY_COUNTRY = """
SELECT
    requirement_type,
    minimum_amount,
    currency,
    bank_statement_required,
    sponsor_required,
    accepted_sponsor_types
FROM financial_requirements
WHERE tenant_id = %s
  AND country_id = %s
  AND is_active = true
ORDER BY updated_at DESC
LIMIT 1
"""

_SELECT_FINANCIAL_BY_PROGRAM = """
SELECT
    requirement_type,
    minimum_amount,
    currency,
    bank_statement_required,
    sponsor_required,
    accepted_sponsor_types
FROM financial_requirements
WHERE tenant_id = %s
  AND program_id = %s
  AND is_active = true
ORDER BY updated_at DESC
LIMIT 1
"""


@dataclass(frozen=True)
class Module6CountryEligibilitySource:
    """Resolved country eligibility content for runtime loaders."""

    tenant_id: str
    country_rule: CountryEligibilityRule


@dataclass(frozen=True)
class Module6UniversityEligibilitySource:
    """Resolved university eligibility content with hierarchy metadata."""

    tenant_id: str
    country_id: str
    university_rule: UniversityEligibilityRule


@dataclass(frozen=True)
class Module6ProgramEligibilitySource:
    """Resolved program eligibility content with hierarchy metadata."""

    tenant_id: str
    university_id: str
    program_rule: ProgramEligibilityRule


def _require_entity_id(value: str, *, field_name: str) -> str:
    """Reject blank entity identifiers before querying."""
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{field_name} must not be empty or whitespace-only.")
    return value.strip()


def _optional_float(value: Any) -> float | None:
    """Convert optional numeric database values to float."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def _optional_str(value: Any) -> str | None:
    """Normalize optional text columns."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _build_component_requirement(rows: Sequence[Mapping[str, Any]]) -> str | None:
    """Build a component requirement summary from english test rows."""
    components: list[str] = []
    for row in rows:
        test_type = _optional_str(row.get("test_type"))
        if test_type is None:
            continue
        for component in ("listening", "reading", "writing", "speaking"):
            score = _optional_float(row.get(f"{component}_score"))
            if score is not None:
                components.append(f"{test_type}:{component}>={score:g}")
    if not components:
        return None
    return ";".join(components)


def _merge_english_requirement(
    *,
    requirement_row: Mapping[str, Any] | None,
    english_rows: Sequence[Mapping[str, Any]],
    fallback_minimum_score: float | None = None,
) -> EnglishRequirement | None:
    """Merge inline and table-backed English requirements."""
    accepted_tests: set[str] = set()
    minimum_score: float | None = fallback_minimum_score

    if requirement_row is not None:
        accepted_tests.update(
            parse_jsonb_string_array(
                requirement_row.get("accepted_english_tests"),
                field_name="accepted_english_tests",
            )
        )
        row_minimum = _optional_float(requirement_row.get("minimum_english_score"))
        if row_minimum is not None:
            minimum_score = (
                row_minimum
                if minimum_score is None
                else max(minimum_score, row_minimum)
            )

    for row in english_rows:
        test_type = _optional_str(row.get("test_type"))
        if test_type:
            accepted_tests.add(test_type)
        row_minimum = _optional_float(row.get("minimum_score"))
        if row_minimum is None:
            row_minimum = _optional_float(row.get("overall_score"))
        if row_minimum is not None:
            minimum_score = (
                row_minimum
                if minimum_score is None
                else max(minimum_score, row_minimum)
            )

    if not accepted_tests and minimum_score is None:
        return None

    return EnglishRequirement(
        accepted_tests=tuple(sorted(accepted_tests)),
        minimum_score=minimum_score if minimum_score is not None else 0.0,
        component_requirement=_build_component_requirement(english_rows),
    )


def _build_financial_requirement(
    *,
    requirement_row: Mapping[str, Any] | None,
    financial_row: Mapping[str, Any] | None,
) -> FinancialRequirement | None:
    """Merge inline and table-backed financial requirements."""
    bank_statement_required = False
    sponsor_allowed = False
    minimum_amount: float | None = None

    if financial_row is not None:
        bank_statement_required = bool(financial_row.get("bank_statement_required"))
        sponsor_allowed = bool(financial_row.get("sponsor_required"))
        sponsor_types = parse_jsonb_string_array(
            financial_row.get("accepted_sponsor_types"),
            field_name="accepted_sponsor_types",
        )
        if sponsor_types:
            sponsor_allowed = True
        minimum_amount = _optional_float(financial_row.get("minimum_amount"))

    if requirement_row is not None:
        inline_amount = _optional_float(requirement_row.get("minimum_financial_amount"))
        if inline_amount is not None:
            minimum_amount = inline_amount
        requirement_type = _optional_str(requirement_row.get("financial_requirement_type"))
        if requirement_type and "bank" in requirement_type.lower():
            bank_statement_required = True

    if (
        not bank_statement_required
        and minimum_amount is None
        and not sponsor_allowed
    ):
        return None

    return FinancialRequirement(
        bank_statement_required=bank_statement_required,
        minimum_amount=minimum_amount,
        sponsor_allowed=sponsor_allowed,
    )


def _build_academic_requirement(
    requirement_row: Mapping[str, Any] | None,
    *,
    extra_qualifications: Sequence[str] = (),
) -> AcademicRequirement | None:
    """Map academic columns from an eligibility requirement row."""
    if requirement_row is None and not extra_qualifications:
        return None

    minimum_percentage = (
        _optional_float(requirement_row.get("minimum_percentage"))
        if requirement_row is not None
        else None
    )
    minimum_cgpa = (
        _optional_float(requirement_row.get("minimum_cgpa"))
        if requirement_row is not None
        else None
    )
    qualifications: list[str] = list(extra_qualifications)
    if requirement_row is not None:
        qualification_level = _optional_str(
            requirement_row.get("minimum_qualification_level")
        )
        if qualification_level:
            qualifications.append(qualification_level)

    if minimum_percentage is None and minimum_cgpa is None and not qualifications:
        return None

    return AcademicRequirement(
        minimum_percentage=minimum_percentage,
        minimum_cgpa=minimum_cgpa,
        accepted_qualifications=tuple(dict.fromkeys(qualifications)),
        accepted_boards=(),
    )


def _append_condition(
    conditions: list[RuleCondition],
    *,
    field: CandidateField,
    operator: ComparisonOperator,
    expected_value: str,
    expected_secondary_value: str | None = None,
) -> None:
    """Append a rule condition when the expected value is meaningful."""
    if operator is ComparisonOperator.EXISTS or expected_value.strip():
        conditions.append(
            RuleCondition(
                field=field.value,
                operator=operator,
                expected_value=expected_value,
                expected_secondary_value=expected_secondary_value,
            )
        )


def _build_country_conditions(
    requirement_row: Mapping[str, Any] | None,
) -> Tuple[RuleCondition, ...]:
    """Build country-level rule conditions from requirement columns."""
    conditions: list[RuleCondition] = []
    _append_condition(
        conditions,
        field=CandidateField.TARGET_COUNTRY,
        operator=ComparisonOperator.EXISTS,
        expected_value="",
    )

    if requirement_row is None:
        return tuple(conditions)

    minimum_age = requirement_row.get("minimum_age")
    if minimum_age is not None:
        _append_condition(
            conditions,
            field=CandidateField.AGE,
            operator=ComparisonOperator.GREATER_EQUAL,
            expected_value=str(minimum_age),
        )

    maximum_age = requirement_row.get("maximum_age")
    if maximum_age is not None:
        _append_condition(
            conditions,
            field=CandidateField.AGE,
            operator=ComparisonOperator.LESS_EQUAL,
            expected_value=str(maximum_age),
        )

    qualification_level = _optional_str(
        requirement_row.get("minimum_qualification_level")
    )
    if qualification_level:
        _append_condition(
            conditions,
            field=CandidateField.LAST_QUALIFICATION,
            operator=ComparisonOperator.IN,
            expected_value=qualification_level,
        )

    if requirement_row.get("work_experience_required"):
        minimum_years = requirement_row.get("minimum_work_experience_years")
        if minimum_years is not None:
            _append_condition(
                conditions,
                field=CandidateField.WORK_EXPERIENCE_YEARS,
                operator=ComparisonOperator.GREATER_EQUAL,
                expected_value=str(minimum_years),
            )

    return tuple(conditions)


def _build_university_conditions(
    requirement_row: Mapping[str, Any] | None,
) -> Tuple[RuleCondition, ...]:
    """Build university-level rule conditions from requirement columns."""
    conditions: list[RuleCondition] = []
    _append_condition(
        conditions,
        field=CandidateField.TARGET_UNIVERSITY,
        operator=ComparisonOperator.EXISTS,
        expected_value="",
    )

    if requirement_row is None:
        return tuple(conditions)

    qualification_level = _optional_str(
        requirement_row.get("minimum_qualification_level")
    )
    if qualification_level:
        _append_condition(
            conditions,
            field=CandidateField.LAST_QUALIFICATION,
            operator=ComparisonOperator.IN,
            expected_value=qualification_level,
        )

    if requirement_row.get("work_experience_required"):
        minimum_years = requirement_row.get("minimum_work_experience_years")
        if minimum_years is not None:
            _append_condition(
                conditions,
                field=CandidateField.WORK_EXPERIENCE_YEARS,
                operator=ComparisonOperator.GREATER_EQUAL,
                expected_value=str(minimum_years),
            )

    return tuple(conditions)


def _build_program_conditions(
    requirement_row: Mapping[str, Any] | None,
) -> Tuple[RuleCondition, ...]:
    """Build program-level rule conditions from requirement columns."""
    conditions: list[RuleCondition] = []
    _append_condition(
        conditions,
        field=CandidateField.TARGET_PROGRAM,
        operator=ComparisonOperator.EXISTS,
        expected_value="",
    )

    if requirement_row is None:
        return tuple(conditions)

    qualification_level = _optional_str(
        requirement_row.get("minimum_qualification_level")
    )
    if qualification_level:
        _append_condition(
            conditions,
            field=CandidateField.LAST_QUALIFICATION,
            operator=ComparisonOperator.IN,
            expected_value=qualification_level,
        )

    accepted_majors = ()
    if requirement_row is not None:
        accepted_majors = parse_jsonb_string_array(
            requirement_row.get("accepted_majors"),
            field_name="accepted_majors",
        )
    if accepted_majors:
        _append_condition(
            conditions,
            field=CandidateField.MAJOR,
            operator=ComparisonOperator.IN,
            expected_value=",".join(accepted_majors),
        )

    required_major = _optional_str(requirement_row.get("required_major"))
    if required_major:
        _append_condition(
            conditions,
            field=CandidateField.MAJOR,
            operator=ComparisonOperator.EQUALS,
            expected_value=required_major,
        )

    if requirement_row.get("work_experience_required"):
        minimum_years = requirement_row.get("minimum_work_experience_years")
        if minimum_years is not None:
            _append_condition(
                conditions,
                field=CandidateField.WORK_EXPERIENCE_YEARS,
                operator=ComparisonOperator.GREATER_EQUAL,
                expected_value=str(minimum_years),
            )

    return tuple(conditions)


def map_country_eligibility_rule(
    *,
    tenant_id: str,
    country_row: Mapping[str, Any],
    requirement_row: Mapping[str, Any] | None,
    english_rows: Sequence[Mapping[str, Any]],
    financial_row: Mapping[str, Any] | None,
) -> CountryEligibilityRule:
    """Map Module 6 country rows to ``CountryEligibilityRule``."""
    country_id = uuid_to_str(country_row["id"], field_name="country_id")
    return CountryEligibilityRule(
        tenant_country_id=country_id,
        country_name=str(country_row["country_name"]),
        conditions=_build_country_conditions(requirement_row),
        english_requirement=_merge_english_requirement(
            requirement_row=requirement_row,
            english_rows=english_rows,
        ),
        financial_requirement=_build_financial_requirement(
            requirement_row=requirement_row,
            financial_row=financial_row,
        ),
        academic_requirement=_build_academic_requirement(requirement_row),
        universities=(),
    )


def map_university_eligibility_rule(
    *,
    university_row: Mapping[str, Any],
    requirement_row: Mapping[str, Any] | None,
    english_rows: Sequence[Mapping[str, Any]],
) -> UniversityEligibilityRule:
    """Map Module 6 university rows to ``UniversityEligibilityRule``."""
    university_id = uuid_to_str(university_row["id"], field_name="university_id")
    return UniversityEligibilityRule(
        tenant_university_id=university_id,
        university_name=str(university_row["university_name"]),
        conditions=_build_university_conditions(requirement_row),
        programs=(),
    )


def map_program_eligibility_rule(
    *,
    program_row: Mapping[str, Any],
    requirement_row: Mapping[str, Any] | None,
    english_rows: Sequence[Mapping[str, Any]],
    financial_row: Mapping[str, Any] | None,
) -> ProgramEligibilityRule:
    """Map Module 6 program rows to ``ProgramEligibilityRule``."""
    program_id = uuid_to_str(program_row["id"], field_name="program_id")
    accepted_majors = ()
    if requirement_row is not None:
        accepted_majors = parse_jsonb_string_array(
            requirement_row.get("accepted_majors"),
            field_name="accepted_majors",
        )
    fallback_minimum_score = (
        _optional_float(requirement_row.get("minimum_english_score"))
        if requirement_row is not None
        else None
    )
    return ProgramEligibilityRule(
        tenant_program_id=program_id,
        program_name=str(program_row["program_name"]),
        level=str(program_row.get("degree_level") or "UNKNOWN"),
        conditions=_build_program_conditions(requirement_row),
        english_requirement=_merge_english_requirement(
            requirement_row=requirement_row,
            english_rows=english_rows,
            fallback_minimum_score=fallback_minimum_score,
        ),
        financial_requirement=_build_financial_requirement(
            requirement_row=None,
            financial_row=financial_row,
        ),
        academic_requirement=_build_academic_requirement(
            requirement_row,
            extra_qualifications=accepted_majors,
        ),
    )


class Module6EligibilityRepository:
    """
    Shared tenant-scoped read repository for Module 6 eligibility requirements.

    Consumed by runtime eligibility data sources. Performs reads only and never
    scans tenant-wide eligibility data outside explicit entity lookups.
    """

    def get_country_eligibility(
        self,
        *,
        tenant_id: str,
        country_id: str,
    ) -> Optional[Module6CountryEligibilitySource]:
        """Return country eligibility content for a membership-referenced country ID."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        scoped_country_id = _require_entity_id(country_id, field_name="country_id")
        return run_async_task(
            self._get_country_eligibility_async(
                tenant_id=scoped_tenant_id,
                country_id=scoped_country_id,
            )
        )

    def get_university_eligibility(
        self,
        *,
        tenant_id: str,
        university_id: str,
    ) -> Optional[Module6UniversityEligibilitySource]:
        """Return university eligibility content for a membership-referenced ID."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        scoped_university_id = _require_entity_id(
            university_id,
            field_name="university_id",
        )
        return run_async_task(
            self._get_university_eligibility_async(
                tenant_id=scoped_tenant_id,
                university_id=scoped_university_id,
            )
        )

    def get_program_eligibility(
        self,
        *,
        tenant_id: str,
        program_id: str,
    ) -> Optional[Module6ProgramEligibilitySource]:
        """Return program eligibility content for a membership-referenced program ID."""
        scoped_tenant_id = require_tenant_id(tenant_id)
        scoped_program_id = _require_entity_id(program_id, field_name="program_id")
        return run_async_task(
            self._get_program_eligibility_async(
                tenant_id=scoped_tenant_id,
                program_id=scoped_program_id,
            )
        )

    async def _get_country_eligibility_async(
        self,
        *,
        tenant_id: str,
        country_id: str,
    ) -> Optional[Module6CountryEligibilitySource]:
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    _SELECT_COUNTRY_BY_ID,
                    (tenant_id, str_to_uuid(country_id, field_name="country_id")),
                )
                country_row = await cur.fetchone()
                if country_row is None:
                    return None

                country_uuid = str_to_uuid(country_id, field_name="country_id")
                await cur.execute(
                    _SELECT_COUNTRY_ELIGIBILITY_REQUIREMENT,
                    (tenant_id, country_uuid),
                )
                requirement_row = await cur.fetchone()

                await cur.execute(
                    _SELECT_ENGLISH_TESTS_BY_COUNTRY,
                    (tenant_id, country_uuid),
                )
                english_rows = await cur.fetchall()

                await cur.execute(
                    _SELECT_FINANCIAL_BY_COUNTRY,
                    (tenant_id, country_uuid),
                )
                financial_row = await cur.fetchone()

        country_data = coerce_row(country_row)
        requirement_data = (
            coerce_row(requirement_row) if requirement_row is not None else None
        )
        english_data = [coerce_row(row) for row in english_rows]
        financial_data = (
            coerce_row(financial_row) if financial_row is not None else None
        )
        return Module6CountryEligibilitySource(
            tenant_id=require_tenant_id(country_data["tenant_id"]),
            country_rule=map_country_eligibility_rule(
                tenant_id=tenant_id,
                country_row=country_data,
                requirement_row=requirement_data,
                english_rows=english_data,
                financial_row=financial_data,
            ),
        )

    async def _get_university_eligibility_async(
        self,
        *,
        tenant_id: str,
        university_id: str,
    ) -> Optional[Module6UniversityEligibilitySource]:
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    _SELECT_UNIVERSITY_BY_ID,
                    (
                        tenant_id,
                        str_to_uuid(university_id, field_name="university_id"),
                    ),
                )
                university_row = await cur.fetchone()
                if university_row is None:
                    return None

                university_uuid = str_to_uuid(
                    university_id,
                    field_name="university_id",
                )
                await cur.execute(
                    _SELECT_UNIVERSITY_ELIGIBILITY_REQUIREMENT,
                    (tenant_id, university_uuid),
                )
                requirement_row = await cur.fetchone()

                await cur.execute(
                    _SELECT_ENGLISH_TESTS_BY_UNIVERSITY,
                    (tenant_id, university_uuid),
                )
                english_rows = await cur.fetchall()

        university_data = coerce_row(university_row)
        requirement_data = (
            coerce_row(requirement_row) if requirement_row is not None else None
        )
        english_data = [coerce_row(row) for row in english_rows]
        return Module6UniversityEligibilitySource(
            tenant_id=require_tenant_id(university_data["tenant_id"]),
            country_id=uuid_to_str(university_data["country_id"], field_name="country_id"),
            university_rule=map_university_eligibility_rule(
                university_row=university_data,
                requirement_row=requirement_data,
                english_rows=english_data,
            ),
        )

    async def _get_program_eligibility_async(
        self,
        *,
        tenant_id: str,
        program_id: str,
    ) -> Optional[Module6ProgramEligibilitySource]:
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    _SELECT_PROGRAM_BY_ID,
                    (tenant_id, str_to_uuid(program_id, field_name="program_id")),
                )
                program_row = await cur.fetchone()
                if program_row is None:
                    return None

                program_uuid = str_to_uuid(program_id, field_name="program_id")
                await cur.execute(
                    _SELECT_PROGRAM_ELIGIBILITY_REQUIREMENT,
                    (tenant_id, program_uuid),
                )
                requirement_row = await cur.fetchone()

                await cur.execute(
                    _SELECT_ENGLISH_TESTS_BY_PROGRAM,
                    (tenant_id, program_uuid),
                )
                english_rows = await cur.fetchall()

                await cur.execute(
                    _SELECT_FINANCIAL_BY_PROGRAM,
                    (tenant_id, program_uuid),
                )
                financial_row = await cur.fetchone()

        program_data = coerce_row(program_row)
        requirement_data = (
            coerce_row(requirement_row) if requirement_row is not None else None
        )
        english_data = [coerce_row(row) for row in english_rows]
        financial_data = (
            coerce_row(financial_row) if financial_row is not None else None
        )
        return Module6ProgramEligibilitySource(
            tenant_id=require_tenant_id(program_data["tenant_id"]),
            university_id=uuid_to_str(
                program_data["university_id"],
                field_name="university_id",
            ),
            program_rule=map_program_eligibility_rule(
                program_row=program_data,
                requirement_row=requirement_data,
                english_rows=english_data,
                financial_row=financial_data,
            ),
        )

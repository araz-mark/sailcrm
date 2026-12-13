"""Business logic for the tenant company profile."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from backend.libs.common.exceptions import DatabaseException
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.settings.src.adapters.company_logo_storage import (
    CompanyLogoStorage,
    get_company_logo_storage,
    is_logo_storage_key,
)
from backend.services.settings.src.api.schemas import (
    CompanyLogoUploadResponse,
    CompanyProfileResponse,
    CompanyProfileUpdateRequest,
    TenantCurrencyResponse,
)
from backend.services.settings.src.domain.constants import DEFAULT_CURRENCY
from backend.services.settings.src.domain.models import LogoUploadFile

logger = get_logger(__name__)

_PROFILE_COLUMNS = """
    id, tenant_id, name, legal_name, email, phone,
    website, address, currency, logo_url, created_at, updated_at
"""


class CompanyProfileService:
    """Read and write the company profile row owned by one tenant."""

    def __init__(self, logo_storage: Optional[CompanyLogoStorage] = None) -> None:
        self._logo_storage = logo_storage or get_company_logo_storage()

    async def get_company_profile(self, tenant_id: str) -> CompanyProfileResponse:
        """Return the tenant profile, or an empty draft when none was saved yet."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    row = await self._fetch_row(cur, tenant_id)
        except Exception as exc:
            logger.error(
                "Error loading company profile tenant_id=%s: %s",
                tenant_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException("Failed to load company profile") from exc

        return await self._to_response(tenant_id, row)

    async def save_company_profile(
        self,
        tenant_id: str,
        request: CompanyProfileUpdateRequest,
    ) -> CompanyProfileResponse:
        """Create or replace the tenant profile, leaving the logo untouched."""
        now = datetime.now(timezone.utc)
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"""
                        INSERT INTO company_profiles (
                            tenant_id, name, legal_name, email, phone,
                            website, address, currency, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (tenant_id) DO UPDATE SET
                            name = EXCLUDED.name,
                            legal_name = EXCLUDED.legal_name,
                            email = EXCLUDED.email,
                            phone = EXCLUDED.phone,
                            website = EXCLUDED.website,
                            address = EXCLUDED.address,
                            currency = EXCLUDED.currency,
                            updated_at = EXCLUDED.updated_at
                        RETURNING {_PROFILE_COLUMNS}
                        """,
                        (
                            tenant_id,
                            request.name,
                            request.legal_name,
                            str(request.email),
                            request.phone,
                            request.website,
                            request.address,
                            request.currency,
                            now,
                            now,
                        ),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except Exception as exc:
            logger.error(
                "Error saving company profile tenant_id=%s: %s",
                tenant_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException("Failed to save company profile") from exc

        if row is None:
            raise DatabaseException("Failed to save company profile")
        return await self._to_response(tenant_id, dict(row))

    async def upload_company_logo(
        self,
        tenant_id: str,
        upload: LogoUploadFile,
    ) -> CompanyLogoUploadResponse:
        """Store the logo object, persist its key on the profile and drop the old file."""
        stored = await self._logo_storage.upload_logo(tenant_id=tenant_id, upload=upload)
        now = datetime.now(timezone.utc)

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    previous_row = await self._fetch_row(cur, tenant_id)
                    await cur.execute(
                        f"""
                        INSERT INTO company_profiles (
                            tenant_id, logo_url, currency, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (tenant_id) DO UPDATE SET
                            logo_url = EXCLUDED.logo_url,
                            updated_at = EXCLUDED.updated_at
                        RETURNING {_PROFILE_COLUMNS}
                        """,
                        (tenant_id, stored.storage_key, DEFAULT_CURRENCY, now, now),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except Exception as exc:
            await self._logo_storage.delete_logo(stored.storage_key)
            logger.error(
                "Error storing company logo tenant_id=%s: %s",
                tenant_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException("Failed to store company logo") from exc

        if row is None:
            raise DatabaseException("Failed to store company logo")

        previous_key = previous_row.get("logo_url") if previous_row else None
        if previous_key and previous_key != stored.storage_key and is_logo_storage_key(previous_key):
            await self._logo_storage.delete_logo(str(previous_key))

        logger.info(
            "Uploaded company logo tenant_id=%s storage_key=%s",
            tenant_id,
            stored.storage_key,
        )
        company = await self._to_response(tenant_id, dict(row), display_logo=stored.display_url)
        return CompanyLogoUploadResponse(logo_url=stored.display_url, company=company)

    async def get_tenant_currency(self, tenant_id: str) -> TenantCurrencyResponse:
        """Return only the display currency, for screens that format prices."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT currency
                        FROM company_profiles
                        WHERE tenant_id = %s
                        LIMIT 1
                        """,
                        (tenant_id,),
                    )
                    row = await cur.fetchone()
        except Exception as exc:
            logger.error(
                "Error loading tenant currency tenant_id=%s: %s",
                tenant_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException("Failed to load tenant currency") from exc

        currency = DEFAULT_CURRENCY
        if row is not None and row.get("currency"):
            currency = str(row["currency"]).upper()
        return TenantCurrencyResponse(currency=currency)

    async def _fetch_row(self, cur: Any, tenant_id: str) -> Optional[dict]:
        await cur.execute(
            f"""
            SELECT {_PROFILE_COLUMNS}
            FROM company_profiles
            WHERE tenant_id = %s
            LIMIT 1
            """,
            (tenant_id,),
        )
        return await cur.fetchone()

    async def _to_response(
        self,
        tenant_id: str,
        row: Optional[dict],
        *,
        display_logo: Optional[str] = None,
    ) -> CompanyProfileResponse:
        if row is None:
            return CompanyProfileResponse(
                tenant_id=tenant_id,
                name="",
                email="",
                phone="",
                currency=DEFAULT_CURRENCY,
            )

        logo_url = display_logo
        if logo_url is None:
            logo_url = await self._logo_storage.resolve_display_url(
                row.get("logo_url"),
                tenant_id=tenant_id,
            )

        return CompanyProfileResponse(
            id=row["id"],
            tenant_id=row["tenant_id"],
            name=row.get("name") or "",
            legal_name=row.get("legal_name"),
            email=row.get("email") or "",
            phone=row.get("phone") or "",
            website=row.get("website"),
            address=row.get("address"),
            currency=str(row.get("currency") or DEFAULT_CURRENCY).upper(),
            logo_url=logo_url,
            created_at=row.get("created_at"),
            updated_at=row.get("updated_at"),
        )


_company_profile_service: Optional[CompanyProfileService] = None


def get_company_profile_service() -> CompanyProfileService:
    """Return the company profile service singleton."""
    global _company_profile_service
    if _company_profile_service is None:
        _company_profile_service = CompanyProfileService()
    return _company_profile_service

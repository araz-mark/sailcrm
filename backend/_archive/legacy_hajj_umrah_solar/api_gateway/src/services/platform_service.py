"""
Platform (Super Admin) console service.

The platform console replaces public self-service signup: a SuperAdmin provisions
tenants, verifies the administrator email and manages subscription dates.

Cross-tenant reads and writes run with the reserved ``platform`` tenant context.
Migration ``u6v7w8x9y0z1`` adds permissive RLS policies for exactly that context,
so the same queries stay correct when RLS is enabled.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import re
import secrets

from backend.libs.db.connection import get_db_connection
from backend.libs.common.exceptions import (
    BusinessLogicException,
    DatabaseException,
    ErrorCode,
    ValidationException,
)
from backend.libs.common.logging import get_logger
from backend.libs.contracts.models.tenant import (
    BillingCycle,
    SubscriptionPlan,
    TenantStatus,
)
from backend.api_gateway.src.services.auth_service import get_auth_service

logger = get_logger(__name__)

# Reserved tenant that owns every SuperAdmin account. It never appears in the
# tenant list and is exempt from subscription expiry enforcement at login.
PLATFORM_TENANT_ID = "platform"

_LIFETIME_YEARS = 20
_TRIAL_DAYS = 4
_DEFAULT_MONTH_DAYS = 30
_DEFAULT_YEAR_DAYS = 365
_EXPIRING_SOON_DAYS = 14

_TENANT_SLUG_UNSAFE = re.compile(r"[^a-z0-9_-]+")

_LIST_COLUMNS = """
SELECT
    t.tenant_id,
    t.name,
    t.status,
    t.tenant_industry,
    t.contact_email,
    t.contact_phone,
    t.contact_address,
    t.logo_url,
    t.created_at,
    ts.plan,
    ts.billing_cycle,
    ts.expires_at,
    ts.trial_ends_at,
    ts.auto_renew,
    adm.user_id AS admin_user_id,
    adm.email AS admin_email,
    adm.name AS admin_name,
    adm.status AS admin_status,
    adm.is_primary_admin AS admin_is_primary_admin,
    adm.email_verified_at AS admin_email_verified_at,
    COALESCE(uc.user_count, 0) AS user_count
"""

# One row per tenant: its subscription plus the primary administrator and a
# total user count. LATERAL keeps this a single round-trip for the console list.
_LIST_FROM = """
FROM tenants t
LEFT JOIN tenant_subscriptions ts ON ts.tenant_id = t.tenant_id
LEFT JOIN LATERAL (
    SELECT
        u.id AS user_id,
        u.email,
        u.name,
        u.status,
        u.is_primary_admin,
        u.email_verified_at
    FROM users u
    WHERE u.tenant_id = t.tenant_id
    ORDER BY u.is_primary_admin DESC NULLS LAST, u.created_at ASC
    LIMIT 1
) adm ON TRUE
LEFT JOIN LATERAL (
    SELECT count(*)::int AS user_count
    FROM users u2
    WHERE u2.tenant_id = t.tenant_id
) uc ON TRUE
WHERE t.tenant_id <> %s
"""


def _enum_text(value: Any) -> Optional[str]:
    """Return the PostgreSQL enum label (upper case) for a schema enum value."""
    if value is None:
        return None
    raw = getattr(value, "value", value)
    text = str(raw).strip()
    return text.upper() or None


def _enum_key(value: Any) -> Optional[str]:
    """Return the lower-case API representation used by the frontend."""
    if value is None:
        return None
    raw = getattr(value, "value", value)
    text = str(raw).strip()
    return text.lower() or None


def _naive_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Normalise timestamps to naive UTC (the columns are timezone-naive)."""
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _slugify(value: str) -> str:
    """Derive a URL-safe tenant id from an organization name."""
    slug = _TENANT_SLUG_UNSAFE.sub("-", (value or "").strip().lower())
    slug = re.sub(r"-+", "-", slug).strip("-")[:50]
    if len(slug) < 3:
        slug = f"{slug or 'workspace'}-hq"
    return slug[:50]


def resolve_subscription_dates(
    *,
    plan: Any,
    billing_cycle: Any,
    expires_at: Optional[datetime] = None,
    trial_ends_at: Optional[datetime] = None,
    now: Optional[datetime] = None,
) -> Tuple[datetime, Optional[datetime]]:
    """
    Work out ``(expires_at, trial_ends_at)`` for a console-provisioned tenant.

    Explicit dates win; otherwise the plan / billing cycle decides the window the
    same way self-service signup did (trial days, or 30/365/20y for paid cycles).
    """
    anchor = now or datetime.utcnow()
    plan_key = _enum_key(plan) or SubscriptionPlan.TRIAL.value
    cycle_key = _enum_key(billing_cycle) or BillingCycle.MONTHLY.value

    expiry = _naive_utc(expires_at)
    if expiry is None:
        if plan_key == SubscriptionPlan.TRIAL.value:
            expiry = anchor + timedelta(days=_TRIAL_DAYS)
        elif cycle_key == BillingCycle.LIFETIME.value:
            expiry = anchor + timedelta(days=365 * _LIFETIME_YEARS)
        elif cycle_key == BillingCycle.YEARLY.value:
            expiry = anchor + timedelta(days=_DEFAULT_YEAR_DAYS)
        else:
            expiry = anchor + timedelta(days=_DEFAULT_MONTH_DAYS)

    trial = _naive_utc(trial_ends_at)
    if trial is None and plan_key == SubscriptionPlan.TRIAL.value:
        trial = expiry
    return expiry, trial


def _tenant_payload(row: Dict[str, Any]) -> Dict[str, Any]:
    """Map a tenant list/detail row onto ``PlatformTenantItem``."""
    admin = None
    if row.get("admin_user_id"):
        admin = {
            "user_id": str(row["admin_user_id"]),
            "email": row["admin_email"],
            "name": row["admin_name"],
            "status": row["admin_status"] or "active",
            "is_primary_admin": bool(row["admin_is_primary_admin"]),
            "email_verified_at": row["admin_email_verified_at"],
        }

    return {
        "tenant_id": row["tenant_id"],
        "name": row["name"],
        "status": _enum_key(row["status"]) or TenantStatus.ACTIVE.value,
        "tenant_industry": row["tenant_industry"],
        "contact_email": row["contact_email"],
        "contact_phone": row["contact_phone"],
        "contact_address": row["contact_address"],
        "logo_url": row["logo_url"],
        "created_at": row["created_at"],
        "plan": _enum_key(row["plan"]),
        "billing_cycle": _enum_key(row["billing_cycle"]),
        "expires_at": row["expires_at"],
        "trial_ends_at": row["trial_ends_at"],
        "auto_renew": row["auto_renew"],
        "admin": admin,
        "user_count": int(row["user_count"] or 0),
    }


class PlatformService:
    """Tenant provisioning and subscription management for the SuperAdmin."""

    @staticmethod
    def _filters(
        search: Optional[str],
        status: Optional[str],
        plan: Optional[str],
    ) -> Tuple[str, List[Any]]:
        clauses: List[str] = []
        params: List[Any] = []

        term = (search or "").strip()
        if term:
            pattern = f"%{term}%"
            clauses.append(
                "AND (t.name ILIKE %s OR t.tenant_id ILIKE %s OR adm.email ILIKE %s)"
            )
            params.extend([pattern, pattern, pattern])

        status_key = _enum_text(status)
        if status_key:
            clauses.append("AND t.status::text = %s")
            params.append(status_key)

        plan_key = _enum_text(plan)
        if plan_key:
            clauses.append("AND ts.plan::text = %s")
            params.append(plan_key)

        return "\n".join(clauses), params

    async def list_tenants(
        self,
        *,
        search: Optional[str] = None,
        status: Optional[str] = None,
        plan: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """Paginated tenant list with the subscription and admin facts."""
        page = max(1, int(page or 1))
        page_size = min(100, max(1, int(page_size or 20)))
        offset = (page - 1) * page_size

        where, filters = self._filters(search, status, plan)
        list_sql = (
            f"{_LIST_COLUMNS}{_LIST_FROM}{where}\n"
            "ORDER BY t.created_at DESC, t.name ASC\n"
            "LIMIT %s OFFSET %s"
        )
        count_sql = f"SELECT count(*)::int AS total {_LIST_FROM}{where}"

        try:
            async with get_db_connection(PLATFORM_TENANT_ID) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        list_sql,
                        [PLATFORM_TENANT_ID, *filters, page_size, offset],
                    )
                    rows = await cur.fetchall()

                    await cur.execute(count_sql, [PLATFORM_TENANT_ID, *filters])
                    total_row = await cur.fetchone()
        except Exception as e:
            logger.error("Failed to list platform tenants: %s", str(e), exc_info=True)
            raise DatabaseException("Failed to load tenants")

        return {
            "items": [_tenant_payload(row) for row in rows],
            "total": int((total_row or {}).get("total") or 0),
            "page": page,
            "page_size": page_size,
        }

    async def get_tenant(self, tenant_id: str) -> Dict[str, Any]:
        """Fetch a single tenant, excluding the reserved platform tenant."""
        tid = (tenant_id or "").strip()
        if not tid or tid == PLATFORM_TENANT_ID:
            raise BusinessLogicException(
                "Tenant not found",
                error_code=ErrorCode.RESOURCE_NOT_FOUND,
            )

        try:
            async with get_db_connection(PLATFORM_TENANT_ID) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"{_LIST_COLUMNS}{_LIST_FROM} AND t.tenant_id = %s",
                        (PLATFORM_TENANT_ID, tid),
                    )
                    row = await cur.fetchone()
        except BusinessLogicException:
            raise
        except Exception as e:
            logger.error("Failed to load tenant %s: %s", tid, str(e), exc_info=True)
            raise DatabaseException("Failed to load tenant")

        if not row:
            raise BusinessLogicException(
                f"Tenant '{tid}' not found",
                error_code=ErrorCode.RESOURCE_NOT_FOUND,
            )
        return _tenant_payload(row)

    async def overview(self) -> Dict[str, Any]:
        """KPI counters for the SuperAdmin overview page."""
        sql = f"""
        SELECT
            count(*)::int AS total_tenants,
            count(*) FILTER (WHERE t.status::text = 'ACTIVE')::int AS active_tenants,
            count(*) FILTER (WHERE ts.plan::text = 'TRIAL')::int AS trial_tenants,
            count(*) FILTER (WHERE t.status::text = 'EXPIRED')::int AS expired_tenants,
            count(*) FILTER (WHERE t.status::text = 'SUSPENDED')::int AS suspended_tenants,
            count(*) FILTER (WHERE adm.email_verified_at IS NULL)::int AS unverified_admins,
            count(*) FILTER (
                WHERE ts.expires_at IS NOT NULL
                  AND ts.expires_at >= NOW()
                  AND ts.expires_at <= NOW() + INTERVAL '{_EXPIRING_SOON_DAYS} days'
            )::int AS expiring_soon
        {_LIST_FROM}
        """

        try:
            async with get_db_connection(PLATFORM_TENANT_ID) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(sql, (PLATFORM_TENANT_ID,))
                    row = await cur.fetchone()
        except Exception as e:
            logger.error("Failed to load platform overview: %s", str(e), exc_info=True)
            raise DatabaseException("Failed to load platform overview")

        row = row or {}
        return {
            "total_tenants": int(row.get("total_tenants") or 0),
            "active_tenants": int(row.get("active_tenants") or 0),
            "trial_tenants": int(row.get("trial_tenants") or 0),
            "expired_tenants": int(row.get("expired_tenants") or 0),
            "suspended_tenants": int(row.get("suspended_tenants") or 0),
            "unverified_admins": int(row.get("unverified_admins") or 0),
            "expiring_soon": int(row.get("expiring_soon") or 0),
        }

    async def _allocate_tenant_id(self, organization_name: str) -> str:
        """Pick an unused tenant id derived from the organization name."""
        base = _slugify(organization_name)
        candidates = [base]
        for _ in range(39):
            candidates.append(f"{base[:40]}-{secrets.token_hex(3)}"[:50])

        async with get_db_connection(PLATFORM_TENANT_ID) as conn:
            async with conn.cursor() as cur:
                for candidate in candidates:
                    if candidate == PLATFORM_TENANT_ID:
                        continue
                    await cur.execute(
                        "SELECT 1 FROM tenants WHERE tenant_id = %s LIMIT 1",
                        (candidate,),
                    )
                    if await cur.fetchone() is None:
                        return candidate

        raise BusinessLogicException(
            "Could not allocate a workspace id. Try a different organization name.",
            error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
        )

    async def create_tenant(
        self,
        *,
        organization_name: str,
        full_name: str,
        email: str,
        password: str,
        phone: Optional[str] = None,
        plan: Any = SubscriptionPlan.TRIAL,
        billing_cycle: Any = None,
        expires_at: Optional[datetime] = None,
        trial_ends_at: Optional[datetime] = None,
        send_verification_email: bool = False,
        actor: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Provision a tenant plus its primary administrator.

        Reuses ``AuthService.register_user`` so the console produces exactly the
        same records the self-service signup used to: tenant, subscription,
        primary ``Admin`` user and a verification token.
        """
        name = (organization_name or "").strip()
        if len(name) < 2:
            raise ValidationException(
                "Organization name is required",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        tenant_id = await self._allocate_tenant_id(name)
        resolved_expiry, resolved_trial = resolve_subscription_dates(
            plan=plan,
            billing_cycle=billing_cycle,
            expires_at=expires_at,
            trial_ends_at=trial_ends_at,
        )

        result = await get_auth_service().register_user(
            email=email,
            password=password,
            tenant_id=tenant_id,
            tenant_name=name,
            name=full_name,
            contact_email=email,
            contact_phone=phone,
            billing_cycle=billing_cycle,
            subscription_plan=plan,
            expires_at_override=resolved_expiry,
            trial_ends_at_override=resolved_trial,
            send_verification_email=send_verification_email,
        )

        logger.info(
            "SuperAdmin %s provisioned tenant '%s' (admin: %s)",
            (actor or {}).get("email"),
            result["tenant_id"],
            email,
        )

        return {
            "message": result["message"],
            "tenant": await self.get_tenant(result["tenant_id"]),
            "user_id": result.get("user_id"),
        }

    async def update_tenant(
        self,
        tenant_id: str,
        *,
        name: Optional[str] = None,
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
        contact_address: Optional[str] = None,
        status: Any = None,
        plan: Any = None,
        billing_cycle: Any = None,
        expires_at: Optional[datetime] = None,
        trial_ends_at: Optional[datetime] = None,
        auto_renew: Optional[bool] = None,
        clear_dates: bool = False,
        actor: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Update tenant profile, lifecycle status and subscription dates."""
        current = await self.get_tenant(tenant_id)

        tenant_fields: Dict[str, Any] = {}
        if name is not None:
            cleaned = name.strip()
            if len(cleaned) < 1:
                raise ValidationException(
                    "Organization name cannot be empty",
                    error_code=ErrorCode.VALIDATION_ERROR,
                )
            tenant_fields["name"] = cleaned
        if contact_email is not None:
            tenant_fields["contact_email"] = str(contact_email)
        if contact_phone is not None:
            tenant_fields["contact_phone"] = contact_phone
        if contact_address is not None:
            tenant_fields["contact_address"] = contact_address
        if status is not None:
            tenant_fields["status"] = _enum_text(status)

        sub_fields: Dict[str, Any] = {}
        if plan is not None:
            sub_fields["plan"] = _enum_text(plan)
        if billing_cycle is not None:
            sub_fields["billing_cycle"] = _enum_text(billing_cycle)
        if auto_renew is not None:
            sub_fields["auto_renew"] = bool(auto_renew)

        if clear_dates:
            sub_fields["expires_at"] = None
            sub_fields["trial_ends_at"] = None
        else:
            if expires_at is not None:
                sub_fields["expires_at"] = _naive_utc(expires_at)
            if trial_ends_at is not None:
                sub_fields["trial_ends_at"] = _naive_utc(trial_ends_at)

        # Renewing an expired tenant should make it usable again: flip the status
        # back to ACTIVE unless the SuperAdmin chose a status explicitly.
        if status is None and current.get("status") == TenantStatus.EXPIRED.value:
            renewed = [
                value
                for value in (sub_fields.get("expires_at"), sub_fields.get("trial_ends_at"))
                if isinstance(value, datetime)
            ]
            if renewed and max(renewed) > datetime.utcnow():
                tenant_fields["status"] = TenantStatus.ACTIVE.name

        if not tenant_fields and not sub_fields:
            return current

        now = datetime.utcnow()
        try:
            async with get_db_connection(PLATFORM_TENANT_ID) as conn:
                if tenant_fields:
                    assignments = ", ".join(f"{column} = %s" for column in tenant_fields)
                    await conn.execute(
                        f"UPDATE tenants SET {assignments}, updated_at = %s "
                        "WHERE tenant_id = %s",
                        (*tenant_fields.values(), now, tenant_id),
                    )

                if sub_fields:
                    assignments = ", ".join(f"{column} = %s" for column in sub_fields)
                    async with conn.cursor() as cur:
                        await cur.execute(
                            f"UPDATE tenant_subscriptions SET {assignments}, updated_at = %s "
                            "WHERE tenant_id = %s",
                            (*sub_fields.values(), now, tenant_id),
                        )
                        updated = cur.rowcount
                    if not updated:
                        await self._insert_subscription(conn, tenant_id, sub_fields, now)

                await conn.commit()
        except BusinessLogicException:
            raise
        except Exception as e:
            logger.error("Failed to update tenant %s: %s", tenant_id, str(e), exc_info=True)
            raise DatabaseException("Failed to update tenant")

        logger.info(
            "SuperAdmin %s updated tenant '%s' (%s)",
            (actor or {}).get("email"),
            tenant_id,
            ", ".join(sorted({*tenant_fields, *sub_fields})),
        )
        return await self.get_tenant(tenant_id)

    @staticmethod
    async def _insert_subscription(
        conn: Any,
        tenant_id: str,
        sub_fields: Dict[str, Any],
        now: datetime,
    ) -> None:
        """Create the subscription row for a tenant that predates subscriptions."""
        from uuid import uuid4

        await conn.execute(
            """
            INSERT INTO tenant_subscriptions
            (id, tenant_id, plan, expires_at, billing_cycle, auto_renew, trial_ends_at, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                uuid4(),
                tenant_id,
                sub_fields.get("plan") or SubscriptionPlan.TRIAL.name,
                sub_fields.get("expires_at"),
                sub_fields.get("billing_cycle") or BillingCycle.MONTHLY.name,
                sub_fields.get("auto_renew", True),
                sub_fields.get("trial_ends_at"),
                now,
                now,
            ),
        )

    async def _primary_admin(self, tenant_id: str) -> Dict[str, Any]:
        """Return the primary administrator row for a tenant."""
        async with get_db_connection(PLATFORM_TENANT_ID) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, email, name, status, is_primary_admin, email_verified_at
                    FROM users
                    WHERE tenant_id = %s
                    ORDER BY is_primary_admin DESC NULLS LAST, created_at ASC
                    LIMIT 1
                    """,
                    (tenant_id,),
                )
                row = await cur.fetchone()

        if not row:
            raise BusinessLogicException(
                f"Tenant '{tenant_id}' has no administrator account",
                error_code=ErrorCode.RESOURCE_NOT_FOUND,
            )
        return row

    async def verify_primary_admin(self, tenant_id: str) -> Dict[str, Any]:
        """
        Mark the tenant administrator email as verified from the console.

        Mirrors ``AuthService.verify_email`` (tokens become unusable, status is
        active) without requiring the invitation link.
        """
        await self.get_tenant(tenant_id)
        now = datetime.utcnow()

        try:
            async with get_db_connection(PLATFORM_TENANT_ID) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        UPDATE users u
                        SET email_verified_at = COALESCE(u.email_verified_at, %s),
                            status = 'active',
                            updated_at = %s
                        WHERE u.id = (
                            SELECT u2.id FROM users u2
                            WHERE u2.tenant_id = %s
                            ORDER BY u2.is_primary_admin DESC NULLS LAST, u2.created_at ASC
                            LIMIT 1
                        )
                        RETURNING u.id, u.email
                        """,
                        (now, now, tenant_id),
                    )
                    row = await cur.fetchone()

                    if row:
                        await cur.execute(
                            """
                            UPDATE email_verification_tokens
                            SET used_at = %s, updated_at = %s
                            WHERE tenant_id = %s AND used_at IS NULL
                            """,
                            (now, now, tenant_id),
                        )
                await conn.commit()
        except Exception as e:
            logger.error(
                "Failed to verify administrator for tenant %s: %s",
                tenant_id,
                str(e),
                exc_info=True,
            )
            raise DatabaseException("Failed to verify administrator email")

        if not row:
            raise BusinessLogicException(
                f"Tenant '{tenant_id}' has no administrator account",
                error_code=ErrorCode.RESOURCE_NOT_FOUND,
            )

        logger.info(
            "Administrator email verified from platform console: %s (tenant: %s)",
            row["email"],
            tenant_id,
        )
        return {
            "message": f"Administrator {row['email']} is now verified and can sign in.",
            "tenant_id": tenant_id,
        }

    async def resend_verification(self, tenant_id: str) -> Dict[str, Any]:
        """Send a fresh verification link to the tenant administrator."""
        await self.get_tenant(tenant_id)
        admin = await self._primary_admin(tenant_id)

        if admin["email_verified_at"] is not None:
            return {
                "message": f"Administrator {admin['email']} is already verified.",
                "tenant_id": tenant_id,
            }

        await get_auth_service().resend_verification_email(
            email=admin["email"],
            tenant_id=tenant_id,
        )
        logger.info(
            "Verification link resent from platform console: %s (tenant: %s)",
            admin["email"],
            tenant_id,
        )
        return {
            "message": f"Verification link sent to {admin['email']}.",
            "tenant_id": tenant_id,
        }


# Global service instance
_platform_service: Optional[PlatformService] = None


def get_platform_service() -> PlatformService:
    """Get the global platform service instance."""
    global _platform_service
    if _platform_service is None:
        _platform_service = PlatformService()
    return _platform_service

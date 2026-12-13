from sqlalchemy import Column, String, DateTime, Boolean, Enum, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from .base import BaseModel
from enum import Enum as PyEnum


class TenantStatus(PyEnum):
    ACTIVE = "active"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    SUSPENDED = "suspended"
    PENDING = "pending"


class SubscriptionPlan(PyEnum):
    TRIAL = "trial"
    PREMIUM = "premium"


class BillingCycle(PyEnum):
    MONTHLY = "monthly"
    YEARLY = "yearly"
    LIFETIME = "lifetime"


class TenantIndustry(PyEnum):
    SOLAR_COMPANIES = "solarcompanies"


class UserRole(PyEnum):
    SUPERADMIN = "SuperAdmin"
    ADMIN = "Admin"
    SALES_USER = "sales_user"
    SUPPORT_USER = "support_user"
    SALES_MANAGER = "sales_manager"
    SUPPORT_MANAGER = "support_manager"
    TICKETING_USER = "ticketing_user"
    BOOKING_USER = "booking_user"
    ACCOUNTANT = "accountant"


class Tenant(BaseModel):
    __tablename__ = 'tenants'

    tenant_id = Column(String(50), unique=True, nullable=False)
    name = Column(String(255), nullable=False)
    status = Column(Enum(TenantStatus), default=TenantStatus.ACTIVE)
    tenant_industry = Column(
        Enum(
            TenantIndustry,
            values_callable=lambda obj: [e.value for e in obj],
            name='tenantindustry',
            native_enum=True,
        ),
        nullable=True,
    )
    contact_email = Column(String(255), nullable=True)
    contact_phone = Column(String(50), nullable=True)
    contact_address = Column(String(255), nullable=True)
    logo_url = Column(String(255), nullable=True)


class TenantSubscription(BaseModel):
    __tablename__ = 'tenant_subscriptions'

    tenant_id = Column(String(50), nullable=False)
    plan = Column(Enum(SubscriptionPlan), nullable=False)
    expires_at = Column(DateTime, nullable=True)
    billing_cycle = Column(Enum(BillingCycle), nullable=True)
    auto_renew = Column(Boolean, default=True)
    trial_ends_at = Column(DateTime, nullable=True)


class User(BaseModel):
    __tablename__ = 'users'

    tenant_id = Column(String(50), nullable=False)
    email = Column(String(255), nullable=False)
    password_hash = Column(String(255), nullable=False)
    name = Column(String(100), nullable=True)
    role = Column(
        Enum(
            UserRole,
            values_callable=lambda obj: [e.value for e in obj],
            name='userrole',
            native_enum=True,
        ),
        default=UserRole.SALES_USER,
    )
    branch_id = Column(UUID(as_uuid=True), nullable=True)
    manager_id = Column(UUID(as_uuid=True), nullable=True)
    # Catalogue categories this sales user receives leads for; empty means the
    # tenant-wide round robin hands them every product.
    assignment_products = Column(
        ARRAY(String(20)),
        nullable=False,
        server_default=text("'{}'::varchar[]"),
    )
    is_primary_admin = Column(Boolean, default=False)
    status = Column(String(20), default='active')
    last_login = Column(DateTime, nullable=True)

    __table_args__ = ({'extend_existing': True},)


class Branch(BaseModel):
    """Tenant branch (office/location)."""

    __tablename__ = 'branches'

    tenant_id = Column(String(50), nullable=False)
    name = Column(String(255), nullable=False)
    city = Column(String(100), nullable=True)
    address = Column(String(255), nullable=True)
    status = Column(String(20), default='active')

    __table_args__ = ({'extend_existing': True},)


class PasswordResetToken(BaseModel):
    """Model for password reset tokens with multi-tenant support."""

    __tablename__ = 'password_reset_tokens'

    user_id = Column(UUID(as_uuid=True), nullable=False)
    tenant_id = Column(String(50), nullable=False)
    token = Column(String(255), nullable=False, unique=True)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)

    __table_args__ = ({'extend_existing': True},)


class UserManagerAssignment(BaseModel):
    """Model for manager-agent relationships with multi-tenant support."""

    __tablename__ = 'user_manager_assignments'

    tenant_id = Column(String(50), nullable=False)
    branch_id = Column(UUID(as_uuid=True), nullable=False)
    manager_id = Column(UUID(as_uuid=True), nullable=False)
    agent_id = Column(UUID(as_uuid=True), nullable=False)

    __table_args__ = ({'extend_existing': True},)

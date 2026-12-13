"""Staff identity model for the SIAL Accountants backend.

The platform was originally a multi-tenant SaaS (tenants, branches,
subscriptions, manager assignments, product routing). The website serves a
single company, so ``users`` is the only identity table and no row carries a
tenant discriminator.

There is no public signup: an administrator creates accounts and sets the
initial password. Users may change their own password from their profile.
"""

from enum import Enum as PyEnum
from typing import Any, Dict, Mapping

from sqlalchemy import Column, DateTime, Enum, Index, String, UniqueConstraint, text

from backend.libs.contracts.models.base import BaseModel

# Columns every API response may expose. ``password_hash`` is deliberately absent.
USER_PUBLIC_COLUMNS = "id, email, name, role, status, last_login, created_at, updated_at"


def serialize_user(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Map a ``users`` row to the public API shape.

    Shared by the auth and user services so the two can never drift on which
    fields (or which enum casts) leave the process.
    """
    return {
        "id": str(row["id"]),
        "email": row["email"],
        "name": row["name"],
        "role": str(row["role"]),
        "status": str(row["status"]),
        "last_login": row["last_login"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class UserRole(PyEnum):
    """Staff roles for the website back office."""

    ADMIN = "admin"  # full access: users, CMS, forms, pricing, reporting
    EDITOR = "editor"  # content + pricing edits, read-only reporting
    VIEWER = "viewer"  # read-only reporting


class UserStatus(PyEnum):
    """Account lifecycle. Deactivation replaces deletion so audit rows survive."""

    ACTIVE = "active"
    INACTIVE = "inactive"


class User(BaseModel):
    """A back-office account belonging to the company."""

    __tablename__ = "users"

    email = Column(String(255), nullable=False)
    password_hash = Column(String(255), nullable=False)
    name = Column(String(150), nullable=True)
    role = Column(
        Enum(
            UserRole,
            values_callable=lambda obj: [e.value for e in obj],
            name="userrole",
            native_enum=True,
        ),
        nullable=False,
        default=UserRole.VIEWER,
        server_default=text("'viewer'::userrole"),
    )
    status = Column(
        String(20),
        nullable=False,
        default=UserStatus.ACTIVE.value,
        server_default=text("'active'"),
    )
    # timestamptz, matching 0001_baseline and the rest of the schema.
    last_login = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # Email is stored lower-cased by the service; the unique constraint is
        # what enforces it at the database level.
        UniqueConstraint("email", name="uq_users_email"),
        # Mirrors ``0001_baseline`` so autogenerate never drops the admin-panel
        # indexes: roster paging on (created_at, id) with role/status filters.
        Index("ix_users_role_status_created_at", "role", "status", "created_at", "id"),
        Index("ix_users_status_created_at", "status", "created_at", "id"),
        Index("ix_users_created_at_id", "created_at", "id"),
        # Trigram indexes behind the roster search (``ILIKE '%term%'``).
        Index(
            "ix_users_email_trgm",
            "email",
            postgresql_using="gin",
            postgresql_ops={"email": "gin_trgm_ops"},
        ),
        Index(
            "ix_users_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        {"extend_existing": True},
    )

"""Add the tenant contacts (leads) and the product lines quoted on them.

Revision ID: a7b8c9d0e1f2
Revises: z1a2b3c4d5e7
Create Date: 2026-11-08

``contacts`` is the row the New contact drawer writes: who the lead is, where it
came from, which pipeline stage it sits in, who owns it, when the next follow-up
is due, and the money summary of the products it asked about. The individual
product lines live in ``contact_products`` so sales reporting can group by
product instead of parsing a blob.

Two lifecycle stamps are kept next to the row so the funnel can be measured
without recomputing history:

* ``sale_at``    — set when the lead enters a pipeline stage the tenant flagged
  as a sale stage (``lead_pipeline_stages.is_sale_stage``), cleared when it
  leaves it again.
* ``closed_at``  — set when ``status`` becomes ``closed``, cleared when the lead
  is reopened. The paired CHECK keeps the flag and the stamp from drifting.

Deduplication is tenant-scoped and deliberately column-specific: one contact per
email and one per phone inside a tenant. Both are partial unique indexes over
live rows only, so a soft-deleted contact frees its email/phone again, and the
phone index reads ``phone_normalized`` so "+92 300 1234567" and "+923001234567"
cannot both exist.

The parked lead-service chain in ``pending_versions`` (``leads`` with its own
enums) is a different, unapplied design and is left untouched.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "a7b8c9d0e1f2"
down_revision = "z1a2b3c4d5e7"
branch_labels = None
depends_on = None

# Mirrors the form's maxLength values and the varchar sizes the API validates
# against, so a rejected payload never reaches the database.
_NAME_MAX_LENGTH = 80
_EMAIL_MAX_LENGTH = 254
_PHONE_MAX_LENGTH = 40
_COMPANY_MAX_LENGTH = 160
_CITY_MAX_LENGTH = 120
_ADDRESS_MAX_LENGTH = 255
_SOURCE_MAX_LENGTH = 120
_OWNER_MAX_LENGTH = 160
_NOTES_MAX_LENGTH = 500
_PRODUCT_NAME_MAX_LENGTH = 160
_PRODUCT_TYPE_MAX_LENGTH = 20

# Mirrors ``ContactStatus`` / ``CONTACT_PRODUCT_TYPES`` on the frontend.
_CONTACT_STATUSES = ("open", "closed")
_PRODUCT_TYPES = ("panels", "inverters", "batteries", "services", "packages", "custom")

# Money columns all share one precision; percentages need room for 100.00 only.
_MONEY = sa.Numeric(14, 2)
_PERCENT = sa.Numeric(5, 2)


def _id_column() -> sa.Column:
    return sa.Column(
        "id",
        UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )


def _tenant_column() -> sa.Column:
    return sa.Column("tenant_id", sa.String(length=50), nullable=False)


def _tenant_fk() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id"],
        ["tenants.tenant_id"],
        ondelete="CASCADE",
    )


def _audit_columns() -> list[sa.Column]:
    """Who touched the row and when, as every tenant table keeps them."""
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", UUID(as_uuid=True), nullable=True),
    ]


def _create_tenant_isolation_policy(table: str) -> None:
    """Scope every row to the tenant in ``app.current_tenant_id``."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {table}_tenant_isolation_policy ON {table}
        FOR ALL
        USING (tenant_id = current_setting('app.current_tenant_id', true))
        WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));
        """
    )
    # Contacts and their lines are only ever read through a resolved tenant_id,
    # so forcing the policy cannot hide a legitimate row.
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")


def _drop_tenant_isolation_policy(table: str) -> None:
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
    op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def upgrade() -> None:
    # ------------------------------------------------------------------ stage flag
    # Which stage means "this deal was won" is tenant vocabulary, not a constant:
    # one installer calls it "Sale", another "Won - Financing".
    op.add_column(
        "lead_pipeline_stages",
        sa.Column(
            "is_sale_stage",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
            comment="Entering this stage stamps contacts.sale_at for sales reporting.",
        ),
    )

    # --------------------------------------------------------------------- contacts
    op.create_table(
        "contacts",
        _id_column(),
        _tenant_column(),
        sa.Column("name", sa.String(length=_NAME_MAX_LENGTH), nullable=False),
        sa.Column("email", sa.String(length=_EMAIL_MAX_LENGTH), nullable=True),
        sa.Column("phone", sa.String(length=_PHONE_MAX_LENGTH), nullable=True),
        sa.Column(
            "phone_normalized",
            sa.String(length=32),
            sa.Computed("regexp_replace(phone, '[^0-9]', '', 'g')", persisted=True),
            nullable=True,
            comment="Digits only; the unique index compares this, not the typed phone.",
        ),
        sa.Column("company", sa.String(length=_COMPANY_MAX_LENGTH), nullable=True),
        sa.Column("city", sa.String(length=_CITY_MAX_LENGTH), nullable=True),
        sa.Column("address", sa.String(length=_ADDRESS_MAX_LENGTH), nullable=True),
        sa.Column(
            "source",
            sa.String(length=_SOURCE_MAX_LENGTH),
            nullable=False,
            comment="Lead source name captured from Settings → Lead sources.",
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'open'"),
            comment="Open while the lead is being worked, closed for any outcome.",
        ),
        sa.Column(
            "owner",
            sa.String(length=_OWNER_MAX_LENGTH),
            nullable=False,
            comment="Display name of the assignee, kept for list views.",
        ),
        sa.Column("assigned_user_id", UUID(as_uuid=True), nullable=True),
        sa.Column("stage_id", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "tags",
            sa.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("notes", sa.String(length=_NOTES_MAX_LENGTH), nullable=True),
        sa.Column(
            "follow_up_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="When the next follow-up is due; null when nothing is scheduled.",
        ),
        sa.Column(
            "last_contacted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "sale_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="Stamped when the lead enters a sale stage; drives sales analytics.",
        ),
        sa.Column(
            "closed_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="Stamped when the lead is closed; drives closed-lead reporting.",
        ),
        # The money summary is stored, not recomputed on read: a quote keeps the
        # numbers it was sent with even after a percentage is edited.
        sa.Column(
            "total_price",
            _MONEY,
            nullable=False,
            server_default=sa.text("0"),
            comment="Sum of quantity x unit price over the contact's lines.",
        ),
        sa.Column(
            "discount_amount",
            _MONEY,
            nullable=False,
            server_default=sa.text("0"),
            comment="Money taken off the total by discount_percent.",
        ),
        sa.Column(
            "discount_percent",
            _PERCENT,
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "gst_amount",
            _MONEY,
            nullable=False,
            server_default=sa.text("0"),
            comment="GST charged on the discounted total, not the gross one.",
        ),
        sa.Column(
            "gst_percent",
            _PERCENT,
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "final_price",
            _MONEY,
            nullable=False,
            server_default=sa.text("0"),
            comment="Discounted total plus GST; the number the quote prints.",
        ),
        sa.Column(
            "deleted_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="Soft delete; frees the email and phone for reuse.",
        ),
        *_audit_columns(),
        _tenant_fk(),
        sa.ForeignKeyConstraint(
            ["assigned_user_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["stage_id"],
            ["lead_pipeline_stages.id"],
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "btrim(name) <> ''",
            name="ck_contacts_name_not_blank",
        ),
        sa.CheckConstraint(
            "btrim(owner) <> ''",
            name="ck_contacts_owner_not_blank",
        ),
        sa.CheckConstraint(
            "btrim(source) <> ''",
            name="ck_contacts_source_not_blank",
        ),
        sa.CheckConstraint(
            _in_list("status", _CONTACT_STATUSES),
            name="ck_contacts_status",
        ),
        sa.CheckConstraint(
            "email IS NULL OR btrim(email) <> ''",
            name="ck_contacts_email_not_blank",
        ),
        sa.CheckConstraint(
            "phone IS NULL OR btrim(phone) <> ''",
            name="ck_contacts_phone_not_blank",
        ),
        # A closed lead always carries the moment it closed, and an open one never
        # does — so "how many leads closed in October" is one indexed range scan.
        sa.CheckConstraint(
            "(status = 'closed') = (closed_at IS NOT NULL)",
            name="ck_contacts_closed_at_matches_status",
        ),
        sa.CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_contacts_discount_percent",
        ),
        sa.CheckConstraint(
            "gst_percent >= 0 AND gst_percent <= 100",
            name="ck_contacts_gst_percent",
        ),
        sa.CheckConstraint(
            "total_price >= 0 AND discount_amount >= 0 AND gst_amount >= 0 "
            "AND final_price >= 0",
            name="ck_contacts_amounts_non_negative",
        ),
    )

    op.execute(
        """
        CREATE UNIQUE INDEX uq_contacts_tenant_email
        ON contacts (tenant_id, lower(email))
        WHERE email IS NOT NULL AND deleted_at IS NULL;
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_contacts_tenant_phone
        ON contacts (tenant_id, phone_normalized)
        WHERE phone_normalized IS NOT NULL AND deleted_at IS NULL;
        """
    )

    op.create_index("ix_contacts_tenant_name", "contacts", ["tenant_id", "name"])
    op.create_index(
        "ix_contacts_tenant_created_at",
        "contacts",
        ["tenant_id", "created_at"],
    )
    op.create_index(
        "ix_contacts_tenant_last_contacted",
        "contacts",
        ["tenant_id", "last_contacted_at"],
    )
    op.create_index("ix_contacts_tenant_status", "contacts", ["tenant_id", "status"])
    op.create_index("ix_contacts_tenant_stage", "contacts", ["tenant_id", "stage_id"])
    op.create_index(
        "ix_contacts_tenant_owner",
        "contacts",
        ["tenant_id", "assigned_user_id"],
    )
    op.create_index("ix_contacts_tenant_source", "contacts", ["tenant_id", "source"])
    # Partial: most leads have no follow-up, no sale and no close stamp, so the
    # indexes stay small and only cover the rows the reports actually scan.
    op.execute(
        """
        CREATE INDEX ix_contacts_tenant_follow_up
        ON contacts (tenant_id, follow_up_at)
        WHERE follow_up_at IS NOT NULL;
        """
    )
    op.execute(
        """
        CREATE INDEX ix_contacts_tenant_sale_at
        ON contacts (tenant_id, sale_at)
        WHERE sale_at IS NOT NULL;
        """
    )
    op.execute(
        """
        CREATE INDEX ix_contacts_tenant_closed_at
        ON contacts (tenant_id, closed_at)
        WHERE closed_at IS NOT NULL;
        """
    )

    # ------------------------------------------------------------- contact products
    op.create_table(
        "contact_products",
        _id_column(),
        _tenant_column(),
        sa.Column(
            "contact_id",
            UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "position",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="Order the lines were added in, so the quote reads as typed.",
        ),
        sa.Column(
            "product_type",
            sa.String(length=_PRODUCT_TYPE_MAX_LENGTH),
            nullable=False,
            comment="Catalogue group the line came from; `custom` was typed by hand.",
        ),
        sa.Column(
            "product_id",
            UUID(as_uuid=True),
            nullable=True,
            comment="Catalogue product the line was copied from; null on a custom line.",
        ),
        sa.Column("name", sa.String(length=_PRODUCT_NAME_MAX_LENGTH), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", _MONEY, nullable=False),
        sa.Column(
            "line_total",
            _MONEY,
            nullable=False,
            comment="quantity x unit_price, stored so reports never recompute it.",
        ),
        *_audit_columns(),
        _tenant_fk(),
        sa.ForeignKeyConstraint(
            ["contact_id"],
            ["contacts.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            _in_list("product_type", _PRODUCT_TYPES),
            name="ck_contact_products_type",
        ),
        sa.CheckConstraint(
            "btrim(name) <> ''",
            name="ck_contact_products_name_not_blank",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_contact_products_quantity"),
        sa.CheckConstraint(
            "unit_price >= 0 AND line_total >= 0",
            name="ck_contact_products_amounts_non_negative",
        ),
        sa.CheckConstraint("position >= 0", name="ck_contact_products_position"),
    )

    op.create_index(
        "ix_contact_products_contact",
        "contact_products",
        ["tenant_id", "contact_id", "position"],
    )
    op.execute(
        """
        CREATE INDEX ix_contact_products_tenant_product
        ON contact_products (tenant_id, product_id)
        WHERE product_id IS NOT NULL;
        """
    )

    _create_tenant_isolation_policy("contacts")
    _create_tenant_isolation_policy("contact_products")


def downgrade() -> None:
    _drop_tenant_isolation_policy("contact_products")
    op.drop_index("ix_contact_products_tenant_product", "contact_products")
    op.drop_index("ix_contact_products_contact", "contact_products")
    op.drop_table("contact_products")

    _drop_tenant_isolation_policy("contacts")
    op.drop_index("ix_contacts_tenant_closed_at", "contacts")
    op.drop_index("ix_contacts_tenant_sale_at", "contacts")
    op.drop_index("ix_contacts_tenant_follow_up", "contacts")
    op.drop_index("ix_contacts_tenant_source", "contacts")
    op.drop_index("ix_contacts_tenant_owner", "contacts")
    op.drop_index("ix_contacts_tenant_stage", "contacts")
    op.drop_index("ix_contacts_tenant_status", "contacts")
    op.drop_index("ix_contacts_tenant_last_contacted", "contacts")
    op.drop_index("ix_contacts_tenant_created_at", "contacts")
    op.drop_index("ix_contacts_tenant_name", "contacts")
    op.execute("DROP INDEX IF EXISTS uq_contacts_tenant_phone;")
    op.execute("DROP INDEX IF EXISTS uq_contacts_tenant_email;")
    op.drop_table("contacts")

    op.drop_column("lead_pipeline_stages", "is_sale_stage")

"""Constants and query vocabulary for the contacts service.

The two enums mirror the CHECK constraints in
``a7b8c9d0e1f2_add_contacts_tables``; a value outside them is rejected by
Pydantic before the database ever sees it.
"""

from __future__ import annotations

from decimal import Decimal
from enum import Enum


class ContactStatus(str, Enum):
    """Values accepted by ``ck_contacts_status``."""

    OPEN = "open"
    CLOSED = "closed"


class ContactProductType(str, Enum):
    """Values accepted by ``ck_contact_products_type``.

    ``CUSTOM`` is the free-typed line with no catalogue product behind it.
    ``ECOMMERCE`` is the tenant's shop catalogue, whose rows live in
    ``ecommerce_products`` rather than in ``products``.
    """

    PANELS = "panels"
    INVERTERS = "inverters"
    BATTERIES = "batteries"
    SERVICES = "services"
    PACKAGES = "packages"
    ECOMMERCE = "ecommerce"
    CUSTOM = "custom"


# A stage literally called "Sale" is the sale stage even before the tenant flips
# the Settings toggle; the dashboard resolves the same pipeline in the same order
# (name first, ``is_sale_stage`` as fallback), so honouring the name here keeps
# the stamp and the Sale card from disagreeing.
SALE_STAGE_NAME = "sale"

# Sort keys arrive as query *values*, which the frontend casing transform leaves
# untouched (``transform.ts`` only rewrites keys) - accept both spellings.
CONTACT_SORT_COLUMNS: dict[str, str] = {
    "name": "name",
    "lastcontactedat": "last_contacted_at",
    "last_contacted_at": "last_contacted_at",
    "createdat": "created_at",
    "created_at": "created_at",
    "followupat": "follow_up_at",
    "follow_up_at": "follow_up_at",
    "finalprice": "final_price",
    "final_price": "final_price",
}
DEFAULT_SORT_COLUMN = "last_contacted_at"
DEFAULT_ORDER = "desc"

DEFAULT_PAGE_SIZE = 10
# The Kanban board reads a pipeline column by column and asks for one large page.
MAX_PAGE_SIZE = 200

# Sentinel the frontend filter bar sends for "no filter".
ALL_FILTER = "all"

# Both numeric columns store two decimals (``numeric(14,2)`` / ``numeric(5,2)``),
# so every computed amount is quantized to this before it is stored or returned.
MONEY_QUANTUM = Decimal("0.01")
PERCENT_QUANTUM = Decimal("0.01")

# The form allows at most five lines per catalogue group; the cap only stops an
# unbounded payload, it is not a product rule.
MAX_PRODUCT_LINES = 100
MAX_TAGS = 20
TAG_MAX_LENGTH = 40

# varchar sizes, kept next to the migration so a validator never lets a value
# reach the database that the column would truncate.
NAME_MAX_LENGTH = 80
EMAIL_MAX_LENGTH = 254
PHONE_MAX_LENGTH = 40
COMPANY_MAX_LENGTH = 160
CITY_MAX_LENGTH = 120
ADDRESS_MAX_LENGTH = 255
SOURCE_MAX_LENGTH = 120
OWNER_MAX_LENGTH = 160
NOTES_MAX_LENGTH = 500
PRODUCT_NAME_MAX_LENGTH = 160

# --- proposals (the invoice document raised on a lead) ----------------------

# A tenant that has not saved a company profile yet still gets a printable
# document; this is the currency its header quotes in until one is saved.
DEFAULT_PROPOSAL_CURRENCY = "USD"

# ``INV-202611-0007``: a fixed prefix, the month the document was raised in and
# that month's own sequence. The prefix is the only part a tenant might later
# want to configure, so it lives here rather than inside the SQL.
PROPOSAL_NUMBER_PREFIX = "INV"
PROPOSAL_NUMBER_SEQUENCE_DIGITS = 4
PROPOSAL_NUMBER_MAX_LENGTH = 40

# Two drawers opening two different leads at the same moment can pick the same
# number; the insert is retried this many times before the conflict is reported.
PROPOSAL_NUMBER_RETRIES = 3
PROPOSAL_NUMBER_CONSTRAINT = "uq_contact_proposals_tenant_number"
PROPOSAL_CONTACT_CONSTRAINT = "uq_contact_proposals_tenant_contact"

# The document prints these two as paragraphs, so they are text rather than the
# 500-character ``contacts.notes`` column.
PROPOSAL_NOTES_MAX_LENGTH = 1000
PROPOSAL_FOOTER_MAX_LENGTH = 300

# --- automatic lead assignment (round robin) -------------------------------

# A captured lead whose product nobody has classified yet joins the shared pool;
# this is the scope its rotation is tracked under, and the same value the
# migration accepts as "every product".
ALL_PRODUCTS_SCOPE = "all"

# Only sales users rotate. Support, ticketing, booking and accounting work their
# own queues and must never be handed a sales lead they did not ask for.
ASSIGNABLE_ROLE = "sales_user"

# The routable catalogue categories. Mirrors ``ASSIGNABLE_PRODUCTS`` in
# migration ``c5d6e7f8g9h0`` and ``ProductCategory`` in the products service;
# a ``custom`` or ``ecommerce`` line has no specialist to route to.
ASSIGNABLE_PRODUCTS: tuple[str, ...] = (
    "panels",
    "inverters",
    "batteries",
    "services",
    "packages",
)

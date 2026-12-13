"""Domain value objects for a tenant's contacts (leads).

Plain frozen dataclasses: the API schemas translate into these at the route
boundary and the service maps rows back out, so neither layer ever hands a raw
dict across the seam.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional
from uuid import UUID

from backend.services.contacts.src.domain.constants import (
    DEFAULT_PAGE_SIZE,
    DEFAULT_SORT_COLUMN,
    MONEY_QUANTUM,
)


def _money(value: Decimal) -> Decimal:
    """Quantize to the two decimals every numeric column stores."""
    return value.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ContactProductLine:
    """One product the lead asked about.

    The name and price are copied in rather than read through ``product_id``: a
    contact is a quote-shaped snapshot, so a later catalogue edit must not
    rewrite a stored lead.
    """

    product_type: str
    name: str
    quantity: int
    unit_price: Decimal
    # ``quantity * unit_price``, derived on construction so a line can never be
    # built with a total that disagrees with its own numbers.
    line_total: Decimal = field(init=False)
    product_id: Optional[UUID] = None
    # Shop products are not ``products`` rows, so their reference is separate;
    # only an ``ecommerce`` line carries one.
    ecommerce_product_id: Optional[UUID] = None
    # Stored row id; absent for a line that has not been written yet.
    id: Optional[UUID] = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "line_total",
            _money(Decimal(self.quantity) * self.unit_price),
        )


@dataclass(frozen=True)
class ContactPricing:
    """Money summary derived from the lines and the two percentages."""

    total_price: Decimal
    discount_percent: Decimal
    discount_amount: Decimal
    gst_percent: Decimal
    gst_amount: Decimal
    final_price: Decimal


@dataclass(frozen=True)
class ContactInput:
    """What a create - or a full replace - supplies.

    Every field is optional because the two callers send different slices: the
    drawer posts the whole form, while a Kanban drag re-sends only the record it
    holds. ``None`` means "leave the stored value alone" for the fields the
    frontend documents that way (``products``, the two percentages, ``stage_id``,
    ``assigned_user_id``, ``tags``) and "clear it" for the plain text columns,
    which the form owns outright.
    """

    name: Optional[str] = None
    source: Optional[str] = None
    status: Optional[str] = None
    owner: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    city: Optional[str] = None
    address: Optional[str] = None
    notes: Optional[str] = None
    assigned_user_id: Optional[UUID] = None
    stage_id: Optional[UUID] = None
    follow_up_at: Optional[datetime] = None
    tags: Optional[tuple[str, ...]] = None
    products: Optional[tuple[ContactProductLine, ...]] = None
    discount_percent: Optional[Decimal] = None
    gst_percent: Optional[Decimal] = None
    # Set by an automated capture (WhatsApp today, the chatbot later): the
    # service hands the lead to the next sales user in round robin instead of
    # leaving it unassigned. A lead the drawer creates keeps its manual
    # assignee, because the agent picked one.
    auto_assign: bool = False


@dataclass(frozen=True)
class ContactQuery:
    """One page request for the contact list."""

    tenant_id: str
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE
    search: Optional[str] = None
    status: Optional[str] = None
    source: Optional[str] = None
    stage_id: Optional[str] = None
    assigned_user_id: Optional[str] = None
    sort: str = DEFAULT_SORT_COLUMN
    order: str = "desc"
    # Assignees the caller may read, resolved from their role by
    # `libs.auth.visibility`. ``None`` means "every lead of the tenant" (admin);
    # an empty tuple means "none", which is not the same thing.
    visible_user_ids: Optional[tuple[UUID, ...]] = None


@dataclass(frozen=True)
class Contact:
    """A stored contact with its lines and its money summary."""

    id: UUID
    name: str
    source: str
    status: str
    owner: str
    tags: tuple[str, ...]
    last_contacted_at: datetime
    created_at: datetime
    updated_at: datetime
    pricing: ContactPricing
    products: tuple[ContactProductLine, ...]
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    city: Optional[str] = None
    address: Optional[str] = None
    notes: Optional[str] = None
    assigned_user_id: Optional[UUID] = None
    stage_id: Optional[UUID] = None
    # When the next follow-up is due; null when nothing is scheduled.
    follow_up_at: Optional[datetime] = None
    # Stamped when the lead entered a stage flagged as a sale stage.
    sale_at: Optional[datetime] = None
    # Stamped when the lead was closed, cleared again on reopen.
    closed_at: Optional[datetime] = None


@dataclass(frozen=True)
class ContactPage:
    """One page of contacts plus the total matching the filters."""

    items: tuple[Contact, ...]
    total: int


@dataclass(frozen=True)
class ProposalCompany:
    """The tenant identity printed above the document.

    Read from ``company_profiles`` when the document is served rather than
    copied into it: an address or logo change must reach every document the
    tenant prints again, and ``logo_url`` is already resolved to a URL a
    browser can load.
    """

    name: str
    currency: str
    logo_url: Optional[str] = None
    legal_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    address: Optional[str] = None


@dataclass(frozen=True)
class ProposalClient:
    """The billed party: the lead itself, as stored at the time of reading."""

    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    city: Optional[str] = None
    address: Optional[str] = None


@dataclass(frozen=True)
class ContactProposalInput:
    """What saving the document supplies.

    ``invoice_date`` is resolved by the service (today on the first save, the
    stored date afterwards), while ``due_date`` follows the payload exactly: a
    cleared picker means "no due date" and must clear the column.
    """

    invoice_date: Optional[date] = None
    due_date: Optional[date] = None
    discount_percent: Optional[Decimal] = None
    gst_percent: Optional[Decimal] = None
    notes: Optional[str] = None
    footer: Optional[str] = None


@dataclass(frozen=True)
class ContactProposal:
    """A document as it would print right now.

    ``products`` and ``pricing`` are derived on read from the lead's
    ``contact_products`` rows, so the document can never disagree with the
    lines it prints; only the header (number, dates, notes, footer, the two
    percentages) lives in ``contact_proposals``.

    ``id``, ``number`` and the stamps are ``None`` until the first save raises
    the document: a lead always answers with a printable draft - the tenant's
    identity, the lead's lines and today's date - so the drawer never opens on
    an empty page and the number is committed to only when the user saves.
    """

    contact_id: UUID
    currency: str
    invoice_date: date
    discount_percent: Decimal
    gst_percent: Decimal
    products: tuple[ContactProductLine, ...]
    pricing: ContactPricing
    company: ProposalCompany
    client: ProposalClient
    id: Optional[UUID] = None
    number: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    due_date: Optional[date] = None
    notes: Optional[str] = None
    footer: Optional[str] = None

    @property
    def saved(self) -> bool:
        """Whether a number was allocated, i.e. the document was committed."""
        return self.id is not None

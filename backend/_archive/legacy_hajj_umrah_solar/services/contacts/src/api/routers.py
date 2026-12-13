"""HTTP routes for a tenant's contacts (leads).

Public surface (all under ``/api/v1/contacts``)::

    GET    ""                        list, filtered and paginated
    POST   ""                        create a lead with its product lines
    GET    "/{contact_id}"           detail incl. the lines and the money summary
    PUT    "/{contact_id}"           replace the editable fields
    DELETE "/{contact_id}"           soft delete, freeing the email and phone
    GET    "/{contact_id}/proposal"  the lead's proposal document, or null
    PUT    "/{contact_id}/proposal"  create-or-replace that document

Handlers stay thin: resolve ``tenant_id`` / ``user_id`` from
``get_current_user``, convert Pydantic to domain objects, call the matching
service, return a schema. No SQL, and no ``HTTPException`` for domain cases -
the typed exceptions bubble to the handler registered in ``main.py``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from backend.libs.auth.permissions import (
    get_current_user,
    get_lead_visibility_scope,
    require_lead_collaborator,
)
from backend.libs.common.exceptions import ValidationException
from backend.services.contacts.src.api.schemas import (
    ContactCreate,
    ContactPageResponse,
    ContactPricingResponse,
    ContactProductLineResponse,
    ContactProposalResponse,
    ContactProposalSave,
    ContactResponse,
    ContactUpdate,
    ContactWrite,
    ProposalClientResponse,
    ProposalCompanyResponse,
)
from backend.services.contacts.src.domain.constants import (
    ALL_FILTER,
    DEFAULT_ORDER,
    DEFAULT_PAGE_SIZE,
    DEFAULT_SORT_COLUMN,
    MAX_PAGE_SIZE,
    ContactStatus,
)
from backend.services.contacts.src.domain.models import (
    Contact,
    ContactInput,
    ContactPricing,
    ContactProductLine,
    ContactProposal,
    ContactProposalInput,
    ContactQuery,
)
from backend.services.contacts.src.services.contact_proposal_service import (
    get_contact_proposal_service,
)
from backend.services.contacts.src.services.contact_service import get_contact_service

router = APIRouter(
    prefix="/api/v1/contacts",
    tags=["Contacts"],
    redirect_slashes=False,
)

# Working a lead is the job of every customer-facing role, so reads and writes
# share one gate; the drawer's own field rules decide who may change what.
_LEAD_ACCESS = require_lead_collaborator()

_STATUS_VALUES = {member.value for member in ContactStatus}


def _decimal(value: Optional[float]) -> Optional[Decimal]:
    """``float`` comes off the wire; ``Decimal`` goes into psycopg's numeric."""
    return None if value is None else Decimal(str(value))


def _filter_value(value: Optional[str]) -> Optional[str]:
    """The filter bar sends ``all`` for "no filter"; so does a cleared select."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned or cleaned.lower() == ALL_FILTER:
        return None
    return cleaned


def _to_input(payload: ContactWrite) -> ContactInput:
    """Map a request body onto the frozen domain input."""
    products: Optional[tuple[ContactProductLine, ...]] = None
    if payload.products is not None:
        # Array order is the line order; the form's row key is not carried in.
        products = tuple(
            ContactProductLine(
                product_type=line.product_type.value,
                product_id=line.product_id,
                ecommerce_product_id=line.ecommerce_product_id,
                name=line.name,
                quantity=line.quantity,
                unit_price=Decimal(str(line.unit_price)),
            )
            for line in payload.products
        )

    return ContactInput(
        name=payload.name,
        source=payload.source,
        status=payload.status.value if payload.status is not None else None,
        owner=payload.owner,
        email=payload.email,
        phone=payload.phone,
        company=payload.company,
        city=payload.city,
        address=payload.address,
        notes=payload.notes,
        assigned_user_id=payload.assigned_user_id,
        stage_id=payload.stage_id,
        follow_up_at=payload.follow_up_at,
        tags=tuple(payload.tags) if payload.tags is not None else None,
        products=products,
        discount_percent=_decimal(payload.discount_percent),
        gst_percent=_decimal(payload.gst_percent),
    )


def _line_responses(
    lines: tuple[ContactProductLine, ...],
) -> list[ContactProductLineResponse]:
    """Map stored lines onto the response rows both the lead and its document print."""
    return [
        ContactProductLineResponse(
            id=line.id,
            product_type=line.product_type,
            product_id=line.product_id,
            ecommerce_product_id=line.ecommerce_product_id,
            name=line.name,
            quantity=line.quantity,
            unit_price=float(line.unit_price),
            line_total=float(line.line_total),
        )
        for line in lines
    ]


def _pricing_response(pricing: ContactPricing) -> ContactPricingResponse:
    """Map the derived money summary onto its wire shape."""
    return ContactPricingResponse(
        total_price=float(pricing.total_price),
        discount_percent=float(pricing.discount_percent),
        discount_amount=float(pricing.discount_amount),
        gst_percent=float(pricing.gst_percent),
        gst_amount=float(pricing.gst_amount),
        final_price=float(pricing.final_price),
    )


def _to_response(contact: Contact) -> ContactResponse:
    """Map a stored contact onto the response schema the frontend expects."""
    return ContactResponse(
        id=contact.id,
        name=contact.name,
        email=contact.email,
        phone=contact.phone,
        company=contact.company,
        city=contact.city,
        address=contact.address,
        source=contact.source,
        status=contact.status,
        owner=contact.owner,
        assigned_user_id=contact.assigned_user_id,
        tags=list(contact.tags),
        notes=contact.notes,
        last_contacted_at=contact.last_contacted_at,
        created_at=contact.created_at,
        updated_at=contact.updated_at,
        stage_id=contact.stage_id,
        follow_up_at=contact.follow_up_at,
        sale_at=contact.sale_at,
        closed_at=contact.closed_at,
        products=_line_responses(contact.products),
        pricing=_pricing_response(contact.pricing),
    )


def _to_proposal_input(payload: ContactProposalSave) -> ContactProposalInput:
    """Map the document body onto the frozen domain input."""
    return ContactProposalInput(
        invoice_date=payload.invoice_date,
        due_date=payload.due_date,
        discount_percent=_decimal(payload.discount_percent),
        gst_percent=_decimal(payload.gst_percent),
        notes=payload.notes,
        footer=payload.footer,
    )


def _to_proposal_response(proposal: ContactProposal) -> ContactProposalResponse:
    """Map a stored document, its composed lines and both identities onto the wire."""
    company = proposal.company
    client = proposal.client

    return ContactProposalResponse(
        id=proposal.id,
        contact_id=proposal.contact_id,
        number=proposal.number,
        saved=proposal.saved,
        currency=proposal.currency,
        invoice_date=proposal.invoice_date,
        due_date=proposal.due_date,
        discount_percent=float(proposal.discount_percent),
        gst_percent=float(proposal.gst_percent),
        notes=proposal.notes,
        footer=proposal.footer,
        products=_line_responses(proposal.products),
        pricing=_pricing_response(proposal.pricing),
        company=ProposalCompanyResponse(
            name=company.name,
            legal_name=company.legal_name,
            email=company.email,
            phone=company.phone,
            website=company.website,
            address=company.address,
            logo_url=company.logo_url,
            currency=company.currency,
        ),
        client=ProposalClientResponse(
            name=client.name,
            email=client.email,
            phone=client.phone,
            company=client.company,
            city=client.city,
            address=client.address,
        ),
        created_at=proposal.created_at,
        updated_at=proposal.updated_at,
    )


@router.get(
    "",
    response_model=ContactPageResponse,
    summary="List contacts",
    description=(
        "Returns one page of the tenant's leads, newest contact first by default. "
        "Every filter accepts `all` to mean 'no filter'."
    ),
)
async def list_contacts(
    status_filter: Optional[str] = Query(
        None,
        alias="status",
        description="open, closed or all",
    ),
    source: Optional[str] = Query(None, max_length=120, description="Lead source name, or all"),
    stage_id: Optional[UUID] = Query(
        None,
        description="Pipeline stage, i.e. the board column the lead sits in",
    ),
    assigned_user_id: Optional[UUID] = Query(None, description="Team member the lead belongs to"),
    search: Optional[str] = Query(
        None,
        max_length=120,
        description="Matches name, company, email, phone or a tag",
    ),
    sort: str = Query(
        DEFAULT_SORT_COLUMN,
        description="lastContactedAt, createdAt, followUpAt, finalPrice or name",
    ),
    order: str = Query(DEFAULT_ORDER, description="asc or desc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_LEAD_ACCESS),
    visible_user_ids: Optional[tuple[UUID, ...]] = Depends(get_lead_visibility_scope),
) -> ContactPageResponse:
    """Return one page of contacts."""
    status_value = _filter_value(status_filter)
    if status_value is not None and status_value not in _STATUS_VALUES:
        raise ValidationException(
            f"status must be one of {', '.join(sorted(_STATUS_VALUES))} or all",
            field="status",
        )

    query = ContactQuery(
        tenant_id=current_user["tenant_id"],
        page=page,
        page_size=page_size,
        search=_filter_value(search),
        status=status_value,
        source=_filter_value(source),
        stage_id=str(stage_id) if stage_id is not None else None,
        assigned_user_id=str(assigned_user_id) if assigned_user_id is not None else None,
        sort=sort,
        order=order,
        visible_user_ids=visible_user_ids,
    )
    result = await get_contact_service().list_contacts(query)

    return ContactPageResponse(
        items=[_to_response(item) for item in result.items],
        total=result.total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=ContactResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a contact",
    description=(
        "Creates a lead and its product lines in one transaction. Email and phone must be "
        "unique inside the tenant; a duplicate answers 409 naming the column."
    ),
)
async def create_contact(
    payload: ContactCreate,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_LEAD_ACCESS),
) -> ContactResponse:
    """Insert a lead, stamping sale_at and closed_at from its stage and status."""
    contact = await get_contact_service().create_contact(
        current_user["tenant_id"],
        current_user["user_id"],
        _to_input(payload),
    )
    return _to_response(contact)


@router.get(
    "/{contact_id}",
    response_model=ContactResponse,
    summary="Get a contact",
    description="Returns one lead with its product lines and money summary.",
)
async def get_contact(
    contact_id: UUID,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_LEAD_ACCESS),
    visible_user_ids: Optional[tuple[UUID, ...]] = Depends(get_lead_visibility_scope),
) -> ContactResponse:
    """Return one contact."""
    contact = await get_contact_service().get_contact(
        current_user["tenant_id"], contact_id, visible_user_ids
    )
    return _to_response(contact)


@router.put(
    "/{contact_id}",
    response_model=ContactResponse,
    summary="Update a contact",
    description=(
        "Replaces the editable fields. Omitted text fields are cleared, while an omitted "
        "product list, stage, assignee or percentage keeps the stored value."
    ),
)
async def update_contact(
    contact_id: UUID,
    payload: ContactUpdate,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_LEAD_ACCESS),
    visible_user_ids: Optional[tuple[UUID, ...]] = Depends(get_lead_visibility_scope),
) -> ContactResponse:
    """Update a lead, re-deriving the money summary and the two lifecycle stamps."""
    contact = await get_contact_service().update_contact(
        current_user["tenant_id"],
        current_user["user_id"],
        contact_id,
        _to_input(payload),
        visible_user_ids,
    )
    return _to_response(contact)


@router.delete(
    "/{contact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a contact",
    description="Soft deletes the lead, which frees its email and phone for reuse.",
)
async def delete_contact(
    contact_id: UUID,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_LEAD_ACCESS),
    visible_user_ids: Optional[tuple[UUID, ...]] = Depends(get_lead_visibility_scope),
) -> Response:
    """Soft delete a lead."""
    await get_contact_service().delete_contact(
        current_user["tenant_id"],
        current_user["user_id"],
        contact_id,
        visible_user_ids,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- proposal document -------------------------------------------------------
# One document per lead, addressed by the lead the drawer is already editing, so
# the client never has to carry a second id around. A lead that has not been
# quoted yet answers ``null`` instead of 404: "no document yet" is a normal
# state that the drawer renders as a blank document with an unsaved number.


@router.get(
    "/{contact_id}/proposal",
    response_model=ContactProposalResponse,
    summary="Get a contact's proposal",
    description=(
        "Returns the invoice-shaped document of this lead. Before its first save it is "
        "answered as a draft - `saved: false`, no number, today's invoice date - so the "
        "drawer can print the tenant identity, the lead's lines and their totals without "
        "writing anything. Lines, totals, the tenant identity and the billed party are "
        "composed on read from the lead and the company profile."
    ),
)
async def get_contact_proposal(
    contact_id: UUID,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_LEAD_ACCESS),
    visible_user_ids: Optional[tuple[UUID, ...]] = Depends(get_lead_visibility_scope),
) -> ContactProposalResponse:
    """Return this lead's document, or the draft that saving it would create."""
    proposal = await get_contact_proposal_service().get_proposal(
        current_user["tenant_id"],
        contact_id,
        visible_user_ids,
    )
    return _to_proposal_response(proposal)


@router.put(
    "/{contact_id}/proposal",
    response_model=ContactProposalResponse,
    summary="Save a contact's proposal",
    description=(
        "Creates the document on the first save - allocating its number from the "
        "tenant's monthly sequence - and replaces its header afterwards. The product "
        "lines stay the lead's: keep them right in the lead form and the document "
        "follows."
    ),
)
async def save_contact_proposal(
    contact_id: UUID,
    payload: ContactProposalSave,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_LEAD_ACCESS),
    visible_user_ids: Optional[tuple[UUID, ...]] = Depends(get_lead_visibility_scope),
) -> ContactProposalResponse:
    """Create or replace this lead's document, re-deriving its totals."""
    proposal = await get_contact_proposal_service().save_proposal(
        current_user["tenant_id"],
        current_user["user_id"],
        contact_id,
        _to_proposal_input(payload),
        visible_user_ids,
    )
    return _to_proposal_response(proposal)

"""Request and response contracts for the contacts endpoints.

The browser speaks camelCase; ``lib/api/transform.ts`` rewrites the keys on the
way in and out, so everything here is snake_case and the field names match the
columns in ``a7b8c9d0e1f2_add_contacts_tables``.

Money crosses the wire as ``float`` (the same convention the catalogue uses) and
is converted to ``Decimal`` at the route boundary, because every numeric column
is ``numeric(14,2)`` and a binary float cannot represent a cent.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.services.contacts.src.domain.constants import (
    ADDRESS_MAX_LENGTH,
    CITY_MAX_LENGTH,
    COMPANY_MAX_LENGTH,
    EMAIL_MAX_LENGTH,
    MAX_PRODUCT_LINES,
    MAX_TAGS,
    NAME_MAX_LENGTH,
    NOTES_MAX_LENGTH,
    OWNER_MAX_LENGTH,
    PHONE_MAX_LENGTH,
    PRODUCT_NAME_MAX_LENGTH,
    PROPOSAL_FOOTER_MAX_LENGTH,
    PROPOSAL_NOTES_MAX_LENGTH,
    SOURCE_MAX_LENGTH,
    TAG_MAX_LENGTH,
    ContactProductType,
    ContactStatus,
)


class ContactProductLineInput(BaseModel):
    """One line of the form's product section.

    The form's row key travels in ``id`` and is deliberately not declared: it is
    a local string such as ``line_3``, meaningless to the API, and a line's order
    is its position in the array. Declaring it as a UUID would reject the form.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    product_type: ContactProductType = Field(
        ...,
        description="Catalogue group the line came from, or custom for a typed line",
    )
    name: str = Field(
        ...,
        min_length=1,
        max_length=PRODUCT_NAME_MAX_LENGTH,
        description="Product name as shown on the quote",
    )
    quantity: int = Field(..., ge=1, description="Units asked for")
    unit_price: float = Field(..., ge=0, description="Price per unit")
    product_id: Optional[UUID] = Field(
        None,
        description="Catalogue product the line was copied from; null on a custom line",
    )
    ecommerce_product_id: Optional[UUID] = Field(
        None,
        description=(
            "Shop product the line was copied from; only an ecommerce line "
            "carries one, because shop products live in their own table"
        ),
    )


class ContactPricingResponse(BaseModel):
    """The money summary; every amount is derived, never editable."""

    total_price: float = Field(..., ge=0, description="Sum of quantity x unit price")
    discount_percent: float = Field(..., ge=0, le=100)
    discount_amount: float = Field(..., ge=0, description="Money taken off the total")
    gst_percent: float = Field(..., ge=0, le=100)
    gst_amount: float = Field(..., ge=0, description="GST charged on the discounted total")
    final_price: float = Field(..., ge=0, description="Discounted total plus GST")


class ContactProductLineResponse(BaseModel):
    """A stored product line."""

    id: UUID = Field(..., description="Row id; the form also uses it as a row key")
    product_type: ContactProductType
    product_id: Optional[UUID] = None
    ecommerce_product_id: Optional[UUID] = None
    name: str
    quantity: int = Field(..., ge=1)
    unit_price: float = Field(..., ge=0)
    line_total: float = Field(..., ge=0, description="quantity x unit price")


class ContactWrite(BaseModel):
    """The fields the drawer and the board send, all optional.

    ``None`` carries two meanings, exactly as the frontend documents them:
    "leave the stored value" for the list, the stage, the assignee and the two
    percentages; "clear it" for the plain text columns the form owns.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    name: Optional[str] = Field(None, min_length=1, max_length=NAME_MAX_LENGTH)
    email: Optional[str] = Field(None, max_length=EMAIL_MAX_LENGTH)
    phone: Optional[str] = Field(None, max_length=PHONE_MAX_LENGTH)
    company: Optional[str] = Field(None, max_length=COMPANY_MAX_LENGTH)
    city: Optional[str] = Field(None, max_length=CITY_MAX_LENGTH)
    address: Optional[str] = Field(None, max_length=ADDRESS_MAX_LENGTH)
    source: Optional[str] = Field(
        None,
        min_length=1,
        max_length=SOURCE_MAX_LENGTH,
        description="Name from Settings -> Lead sources",
    )
    status: Optional[ContactStatus] = Field(
        None,
        description="open while the lead is worked, closed for any outcome",
    )
    owner: Optional[str] = Field(
        None,
        max_length=OWNER_MAX_LENGTH,
        description="Display name; resolved from assigned_user_id when that is sent",
    )
    assigned_user_id: Optional[UUID] = Field(
        None,
        description="Team member the lead belongs to; omitted keeps the stored one",
    )
    notes: Optional[str] = Field(None, max_length=NOTES_MAX_LENGTH)
    stage_id: Optional[UUID] = Field(
        None,
        description="Pipeline stage, i.e. the board column; omitted keeps the stored one",
    )
    follow_up_at: Optional[datetime] = Field(
        None,
        description="When the next follow-up is due; omitted clears it",
    )
    tags: Optional[list[str]] = Field(None, description="Free labels; omitted keeps the stored ones")
    products: Optional[list[ContactProductLineInput]] = Field(
        None,
        description="Replaces the stored lines as a whole; omitted keeps them",
    )
    discount_percent: Optional[float] = Field(
        None,
        ge=0,
        le=100,
        description="Percentage taken off the total; omitted keeps the stored rate",
    )
    gst_percent: Optional[float] = Field(
        None,
        ge=0,
        le=100,
        description="Percentage charged on the discounted total; omitted keeps it",
    )

    @field_validator("email", "phone", "company", "city", "address", "notes", "owner")
    @classmethod
    def _blank_to_none(cls, value: Optional[str]) -> Optional[str]:
        """The columns are CHECKed against blank text, so '' becomes NULL."""
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        if value is None:
            return None

        cleaned: list[str] = []
        for tag in value:
            text = " ".join((tag or "").split())
            if not text:
                continue
            if len(text) > TAG_MAX_LENGTH:
                raise ValueError(f"Keep each tag under {TAG_MAX_LENGTH} characters")
            if text not in cleaned:
                cleaned.append(text)

        if len(cleaned) > MAX_TAGS:
            raise ValueError(f"Use at most {MAX_TAGS} tags")
        return cleaned

    @field_validator("products")
    @classmethod
    def _cap_lines(
        cls,
        value: Optional[list[ContactProductLineInput]],
    ) -> Optional[list[ContactProductLineInput]]:
        if value is not None and len(value) > MAX_PRODUCT_LINES:
            raise ValueError(f"Use at most {MAX_PRODUCT_LINES} product lines")
        return value


class ContactCreate(ContactWrite):
    """A new lead: name and source are the two columns the row cannot live without."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "name": "Imran Sheikh",
                "email": "imran@sunvoltenergy.pk",
                "phone": "+92 300 1112233",
                "company": "SunVolt Energy",
                "city": "Karachi",
                "source": "whatsapp",
                "status": "open",
                "assigned_user_id": "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0",
                "follow_up_at": "2026-11-12T10:30:00Z",
                "products": [
                    {
                        "product_type": "panels",
                        "name": "Tiger Neo 580 W",
                        "quantity": 40,
                        "unit_price": 148,
                    }
                ],
                "discount_percent": 5,
                "gst_percent": 18,
            }
        },
    )

    name: str = Field(..., min_length=1, max_length=NAME_MAX_LENGTH)
    source: str = Field(..., min_length=1, max_length=SOURCE_MAX_LENGTH)
    status: ContactStatus = Field(
        ContactStatus.OPEN,
        description="open while the lead is worked, closed for any outcome",
    )


class ContactUpdate(ContactWrite):
    """A replace; an omitted key leaves the stored value (or clears it) as documented."""


class ContactResponse(BaseModel):
    """A stored contact, matching the frontend ``Contact`` interface."""

    id: UUID
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    city: Optional[str] = None
    address: Optional[str] = None
    source: str
    status: ContactStatus
    owner: str
    assigned_user_id: Optional[UUID] = None
    tags: list[str] = Field(default_factory=list)
    notes: Optional[str] = None
    last_contacted_at: datetime
    created_at: datetime
    updated_at: datetime
    stage_id: Optional[UUID] = None
    follow_up_at: Optional[datetime] = Field(
        None,
        description="When the next follow-up is due; null when nothing is scheduled",
    )
    sale_at: Optional[datetime] = Field(
        None,
        description="Stamped when the lead entered a stage flagged as a sale stage",
    )
    closed_at: Optional[datetime] = Field(
        None,
        description="Stamped when the lead was closed; drives closed-lead reporting",
    )
    products: list[ContactProductLineResponse] = Field(default_factory=list)
    pricing: ContactPricingResponse


class ContactPageResponse(BaseModel):
    """One page of contacts, matching the frontend ``Paginated`` shape."""

    items: list[ContactResponse] = Field(..., description="Rows for the requested page")
    total: int = Field(..., ge=0, description="Total rows matching the filters")
    page: int = Field(..., ge=1, description="Current page (1-based)")
    page_size: int = Field(..., ge=1, description="Rows per page")


class ProposalCompanyResponse(BaseModel):
    """Tenant identity printed above the document, read from ``company_profiles``.

    Every field is optional except the currency: a tenant may upload a logo
    before it ever saves a profile, and the document still has to render.
    """

    name: str = Field("", description="Trading name; empty until the profile is saved")
    legal_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    address: Optional[str] = None
    logo_url: Optional[str] = Field(
        None,
        description="Browser-ready URL, signed when the logo lives in private storage",
    )
    currency: str = Field(..., min_length=3, max_length=3, description="ISO code printed")


class ProposalClientResponse(BaseModel):
    """The billed party: the lead's own contact details."""

    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    city: Optional[str] = None
    address: Optional[str] = None


class ContactProposalWrite(BaseModel):
    """The header fields the document lets the user edit.

    The product lines are not part of this body: they are the lead's, and the
    document prints them as they stand. Read literally, ``due_date`` follows the
    payload (a cleared picker means "no due date"), while an omitted
    ``invoice_date`` or percentage keeps the stored one.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    invoice_date: Optional[date] = Field(
        None,
        description="Date printed as the invoice date; omitted keeps today/the stored date",
    )
    due_date: Optional[date] = Field(
        None,
        description="Payment due date; omitted or null prints no due date",
    )
    discount_percent: Optional[float] = Field(
        None,
        ge=0,
        le=100,
        description="Document discount; omitted keeps the stored rate",
    )
    gst_percent: Optional[float] = Field(
        None,
        ge=0,
        le=100,
        description="GST charged on the discounted subtotal; omitted keeps the stored rate",
    )
    notes: Optional[str] = Field(
        None,
        max_length=PROPOSAL_NOTES_MAX_LENGTH,
        description="Payment terms or message printed under the totals",
    )
    footer: Optional[str] = Field(
        None,
        max_length=PROPOSAL_FOOTER_MAX_LENGTH,
        description="Closing line printed at the bottom of the document",
    )

    @field_validator("notes", "footer")
    @classmethod
    def _blank_to_none(cls, value: Optional[str]) -> Optional[str]:
        """The columns are plain text, so whitespace-only input becomes NULL."""
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ContactProposalSave(ContactProposalWrite):
    """Body of the create-or-replace save; an empty body saves the defaults."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "invoice_date": "2026-11-12",
                "due_date": "2026-11-26",
                "discount_percent": 5,
                "gst_percent": 18,
                "notes": "50% advance with the purchase order, balance on commissioning.",
                "footer": "Thank you for your business.",
            }
        },
    )


class ContactProposalResponse(BaseModel):
    """A document with the lines, the money and both identities it prints.

    ``saved`` separates a document that was committed (and therefore carries a
    number) from the draft a lead answers with before its first save; the
    drawer prints both and only the save button differs.
    """

    id: Optional[UUID] = Field(None, description="Document id; null while it is a draft")
    contact_id: UUID
    number: Optional[str] = Field(
        None,
        description="Number printed on the document, e.g. INV-202611-0007; null while it is a draft",
    )
    saved: bool = Field(..., description="False until the document has been saved once")
    currency: str = Field(..., min_length=3, max_length=3)
    invoice_date: date
    due_date: Optional[date] = None
    discount_percent: float = Field(..., ge=0, le=100)
    gst_percent: float = Field(..., ge=0, le=100)
    notes: Optional[str] = None
    footer: Optional[str] = None
    products: list[ContactProductLineResponse] = Field(
        default_factory=list,
        description="The lead's product lines, printed as they stand",
    )
    pricing: ContactPricingResponse = Field(
        ...,
        description="Money derived from the lines and the document's two percentages",
    )
    company: ProposalCompanyResponse
    client: ProposalClientResponse
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

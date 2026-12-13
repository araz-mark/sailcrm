"""Business logic for the proposal document raised on a lead.

A *proposal* here is the invoice-shaped document the contact drawer prints: the
tenant identity from ``company_profiles``, the billed lead, the lead's product
lines and the money those lines add up to, wrapped in a numbered header that
carries the invoice date, the due date, the payment notes and a footer.

Two design rules shape the whole module:

* the header is stored (``contact_proposals``) because a document number and a
  due date are facts the client was told, not something to recompute;
* the lines and every derived amount are *not* stored: they are read from
  ``contact_products`` and recomputed through ``compute_pricing`` - the same
  function the lead form and the stored quote use - so the printed rows, the
  printed totals and the quote can never drift apart by a cent.

The document therefore lives at exactly one address per lead. ``save_proposal``
is an upsert on that address: the drawer opens the lead's document, edits it and
saves, and the first save is the one that allocates the number. Nothing is
written just because somebody looked - a lead without a document still answers
with a *draft* (``_draft``): the tenant identity, the lead's lines and today's
date, printable but not yet numbered.

Dates are plain ``date`` values (no clock time): an invoice date is what the
paper says, and a timezone-shifted timestamp would print the wrong day.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Mapping, NoReturn, Optional, Sequence
from uuid import UUID

from psycopg import AsyncCursor, errors as psycopg_errors

from backend.libs.common.exceptions import (
    BusinessLogicException,
    DatabaseException,
    ErrorCode,
    HUPlatformException,
    ValidationException,
)
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.contacts.src.adapters.company_logo import company_logo_url
from backend.services.contacts.src.domain.constants import (
    DEFAULT_PROPOSAL_CURRENCY,
    PERCENT_QUANTUM,
    PROPOSAL_NUMBER_PREFIX,
    PROPOSAL_NUMBER_RETRIES,
    PROPOSAL_NUMBER_SEQUENCE_DIGITS,
)
from backend.services.contacts.src.domain.models import (
    ContactProductLine,
    ContactProposal,
    ContactProposalInput,
    ProposalClient,
    ProposalCompany,
)
from backend.services.contacts.src.services.contact_service import compute_pricing

logger = get_logger(__name__)

_TABLE = "contact_proposals"
_CONTACTS_TABLE = "contacts"
_LINES_TABLE = "contact_products"
# Read-only join target owned by the settings service; the document needs the
# identity it prints, not the ability to edit it.
_COMPANY_TABLE = "company_profiles"

_COLUMNS = (
    "id, contact_id, proposal_number, currency, invoice_date, due_date, "
    "discount_percent, gst_percent, notes, footer, created_at, updated_at"
)

_CONTACT_COLUMNS = (
    "id, assigned_user_id, name, email, phone, company, city, address, "
    "discount_percent, gst_percent"
)

_LINE_COLUMNS = (
    "id, contact_id, product_type, product_id, ecommerce_product_id, name, "
    "quantity, unit_price, line_total"
)

_COMPANY_COLUMNS = "name, legal_name, email, phone, website, address, currency, logo_url"


def _percent(value: Optional[Decimal | float | int]) -> Decimal:
    """Clamp to 0..100 and quantize to the ``numeric(5,2)`` the column stores.

    Column values arrive as ``Decimal``, but a caller - or a driver loader - may
    hand over a plain number; going through ``str`` keeps the binary noise of a
    float out of the money maths.
    """
    current = Decimal("0") if value is None else Decimal(str(value))
    clamped = min(Decimal("100"), max(Decimal("0"), current))
    return clamped.quantize(PERCENT_QUANTUM, rounding=ROUND_HALF_UP)


def _clean_text(value: Optional[str]) -> Optional[str]:
    """Trim, and treat whitespace-only input as absent."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _constraint_name(exc: Exception) -> Optional[str]:
    diag = getattr(exc, "diag", None)
    return getattr(diag, "constraint_name", None) if diag is not None else None


def _contact_not_found(contact_id: UUID | str) -> BusinessLogicException:
    return BusinessLogicException(
        "Contact not found",
        error_code=ErrorCode.RESOURCE_NOT_FOUND,
        details={"id": str(contact_id)},
    )


def _ensure_contact_visible(
    visible_user_ids: Optional[tuple[UUID, ...]],
    contact: Mapping[str, Any],
    contact_id: UUID | str,
) -> None:
    """Treat a lead outside the caller's role scope as missing.

    A document is only a view of its lead, so it inherits the lead's visibility:
    a sales user must not be able to print a colleague's quote by guessing its
    id, and an out-of-scope id must not reveal that the lead exists.
    """
    if visible_user_ids is None:
        return
    assigned_user_id = contact.get("assigned_user_id")
    if assigned_user_id is not None and assigned_user_id in set(visible_user_ids):
        return
    raise _contact_not_found(contact_id)


def _raise_db_error(exc: Exception, *, context: str) -> NoReturn:
    """Translate a driver error into the exception type the API maps."""
    if isinstance(exc, psycopg_errors.UniqueViolation):
        raise BusinessLogicException(
            "This document number was taken by a simultaneous save; try again",
            error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            details={"constraint": _constraint_name(exc)},
        ) from exc

    if isinstance(exc, psycopg_errors.CheckViolation):
        raise ValidationException(
            "One of the values is not allowed on the document",
            details={"constraint": _constraint_name(exc)},
        ) from exc

    if isinstance(exc, psycopg_errors.ForeignKeyViolation):
        raise ValidationException(
            "That lead or team member no longer exists",
            details={"constraint": _constraint_name(exc)},
        ) from exc

    raise DatabaseException(f"{context} failed") from exc


def _to_line(row: Mapping[str, Any]) -> ContactProductLine:
    """Map a ``contact_products`` row onto the frozen domain line."""
    return ContactProductLine(
        id=row["id"],
        product_type=row["product_type"],
        product_id=row["product_id"],
        ecommerce_product_id=row["ecommerce_product_id"],
        name=row["name"],
        quantity=row["quantity"],
        unit_price=row["unit_price"],
    )


def _client(contact: Mapping[str, Any]) -> ProposalClient:
    """The billed party is the lead itself, as stored when the document is read."""
    return ProposalClient(
        name=contact["name"],
        email=contact["email"],
        phone=contact["phone"],
        company=contact["company"],
        city=contact["city"],
        address=contact["address"],
    )


def _to_proposal(
    context: "_DocumentContext",
    row: Mapping[str, Any],
) -> ContactProposal:
    """Map a header row plus the lead it belongs to onto the domain document."""
    discount_percent = _percent(row["discount_percent"])
    gst_percent = _percent(row["gst_percent"])
    pricing = compute_pricing(context.lines, discount_percent, gst_percent)

    return ContactProposal(
        id=row["id"],
        contact_id=row["contact_id"],
        number=row["proposal_number"],
        currency=row["currency"],
        invoice_date=row["invoice_date"],
        due_date=row["due_date"],
        discount_percent=discount_percent,
        gst_percent=gst_percent,
        notes=row["notes"],
        footer=row["footer"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        products=context.lines,
        pricing=pricing,
        company=context.company,
        client=_client(context.contact),
    )


def _draft(context: "_DocumentContext") -> ContactProposal:
    """The document as the first save would create it, before any number exists.

    Seeded exactly like ``_insert`` seeds a new row - today's invoice date, the
    lead's own discount and GST - so what the drawer previews is what saving
    then stores.
    """
    discount_percent = _percent(context.contact["discount_percent"])
    gst_percent = _percent(context.contact["gst_percent"])

    return ContactProposal(
        contact_id=context.contact["id"],
        currency=context.company.currency,
        invoice_date=context.today,
        discount_percent=discount_percent,
        gst_percent=gst_percent,
        products=context.lines,
        pricing=compute_pricing(context.lines, discount_percent, gst_percent),
        company=context.company,
        client=_client(context.contact),
    )


@dataclass(frozen=True)
class _DocumentContext:
    """Everything a document prints that does not live in its own table."""

    contact: Mapping[str, Any]
    lines: tuple[ContactProductLine, ...]
    company: ProposalCompany
    today: date


class ContactProposalService:
    """Read and save the proposal document of one lead."""

    async def get_proposal(
        self,
        tenant_id: str,
        contact_id: UUID | str,
        visible_user_ids: Optional[tuple[UUID, ...]] = None,
    ) -> ContactProposal:
        """Return the lead's document; before the first save, a printable draft."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    context = await self._load_context(
                        cur, tenant_id, contact_id, visible_user_ids
                    )
                    row = await self._read_row(cur, tenant_id, contact_id)
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            logger.error(
                "Error loading the proposal of contact %s tenant_id=%s: %s",
                contact_id,
                tenant_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException("Loading the proposal failed") from exc

        return _draft(context) if row is None else _to_proposal(context, row)

    async def save_proposal(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        contact_id: UUID | str,
        data: ContactProposalInput,
        visible_user_ids: Optional[tuple[UUID, ...]] = None,
    ) -> ContactProposal:
        """Create the document or replace its header; the first save numbers it.

        A simultaneous save of the same lead (two drawers) or of another lead in
        the same month (same next number) collides on a unique index; the write
        is retried so the caller never has to explain a number race.
        """
        last_error: Optional[Exception] = None

        for _attempt in range(PROPOSAL_NUMBER_RETRIES):
            try:
                return await self._save_once(
                    tenant_id, actor_id, contact_id, data, visible_user_ids
                )
            except psycopg_errors.UniqueViolation as exc:
                last_error = exc

        logger.error(
            "Could not allocate a proposal number contact_id=%s tenant_id=%s",
            contact_id,
            tenant_id,
        )
        _raise_db_error(last_error, context="Saving the proposal")

    async def _save_once(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        contact_id: UUID | str,
        data: ContactProposalInput,
        visible_user_ids: Optional[tuple[UUID, ...]] = None,
    ) -> ContactProposal:
        """One create-or-replace attempt inside its own transaction."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    context = await self._load_context(
                        cur, tenant_id, contact_id, visible_user_ids
                    )
                    existing = await self._read_row(cur, tenant_id, contact_id)

                    if existing is None:
                        row = await self._insert(cur, tenant_id, actor_id, context, data)
                    else:
                        row = await self._update(cur, tenant_id, actor_id, existing, data)
                await conn.commit()
        except HUPlatformException:
            raise
        except psycopg_errors.UniqueViolation:
            # Retried by `save_proposal`; translated there when retries run out.
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            _raise_db_error(exc, context="Saving the proposal")

        return _to_proposal(context, row)

    async def _insert(
        self,
        cur: AsyncCursor,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        context: _DocumentContext,
        data: ContactProposalInput,
    ) -> Mapping[str, Any]:
        """Write a new header, seeded from the lead's own quote and percentages."""
        invoice_date = data.invoice_date or context.today
        due_date = data.due_date
        self._validate_due_date(due_date, invoice_date)

        # A fresh document quotes the lead as it stands: its currency and the
        # rates the sales team already applied. Only later edits move them.
        discount_percent = _percent(
            data.discount_percent
            if data.discount_percent is not None
            else context.contact["discount_percent"]
        )
        gst_percent = _percent(
            data.gst_percent
            if data.gst_percent is not None
            else context.contact["gst_percent"]
        )
        number = await self._next_number(cur, tenant_id, context.today)

        await cur.execute(
            f"""
            INSERT INTO {_TABLE} (
                tenant_id, contact_id, proposal_number, currency, invoice_date,
                due_date, discount_percent, gst_percent, notes, footer,
                created_by, updated_by
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {_COLUMNS}
            """,
            (
                tenant_id,
                context.contact["id"],
                number,
                context.company.currency,
                invoice_date,
                due_date,
                discount_percent,
                gst_percent,
                _clean_text(data.notes),
                _clean_text(data.footer),
                actor_id,
                actor_id,
            ),
        )
        row = await cur.fetchone()
        if row is None:
            raise DatabaseException("Creating the proposal returned no row")
        return row

    async def _update(
        self,
        cur: AsyncCursor,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        existing: Mapping[str, Any],
        data: ContactProposalInput,
    ) -> Mapping[str, Any]:
        """Replace the header; the number and currency are what the client saw."""
        invoice_date = data.invoice_date or existing["invoice_date"]
        due_date = data.due_date
        self._validate_due_date(due_date, invoice_date)

        discount_percent = _percent(
            data.discount_percent
            if data.discount_percent is not None
            else existing["discount_percent"]
        )
        gst_percent = _percent(
            data.gst_percent if data.gst_percent is not None else existing["gst_percent"]
        )

        await cur.execute(
            f"""
            UPDATE {_TABLE}
            SET invoice_date = %s,
                due_date = %s,
                discount_percent = %s,
                gst_percent = %s,
                notes = %s,
                footer = %s,
                updated_by = %s,
                updated_at = now()
            WHERE tenant_id = %s AND id = %s::uuid
            RETURNING {_COLUMNS}
            """,
            (
                invoice_date,
                due_date,
                discount_percent,
                gst_percent,
                _clean_text(data.notes),
                _clean_text(data.footer),
                actor_id,
                tenant_id,
                str(existing["id"]),
            ),
        )
        row = await cur.fetchone()
        if row is None:
            raise DatabaseException("Updating the proposal returned no row")
        return row

    @staticmethod
    def _validate_due_date(due_date: Optional[date], invoice_date: date) -> None:
        """A due date before the invoice date would print as already overdue."""
        if due_date is not None and due_date < invoice_date:
            raise ValidationException(
                "The due date cannot be before the invoice date",
                field="due_date",
            )

    @staticmethod
    async def _next_number(cur: AsyncCursor, tenant_id: str, today: date) -> str:
        """Allocate the next ``INV-YYYYMM-####`` for this tenant and month."""
        prefix = f"{PROPOSAL_NUMBER_PREFIX}-{today:%Y%m}-"
        await cur.execute(
            f"SELECT proposal_number FROM {_TABLE} "
            "WHERE tenant_id = %s AND proposal_number LIKE %s "
            "ORDER BY proposal_number DESC LIMIT 1",
            (tenant_id, f"{prefix}%"),
        )
        row = await cur.fetchone()

        sequence = 1
        if row is not None:
            tail = str(row["proposal_number"]).rsplit("-", 1)[-1]
            sequence = int(tail) + 1 if tail.isdigit() else 1

        return f"{prefix}{sequence:0{PROPOSAL_NUMBER_SEQUENCE_DIGITS}d}"

    async def _load_context(
        self,
        cur: AsyncCursor,
        tenant_id: str,
        contact_id: UUID | str,
        visible_user_ids: Optional[tuple[UUID, ...]] = None,
    ) -> _DocumentContext:
        """Load the lead, its lines and the tenant identity, or raise 404."""
        await cur.execute(
            f"SELECT {_CONTACT_COLUMNS} FROM {_CONTACTS_TABLE} "
            "WHERE tenant_id = %s AND id = %s::uuid AND deleted_at IS NULL",
            (tenant_id, str(contact_id)),
        )
        contact = await cur.fetchone()
        if contact is None:
            raise _contact_not_found(contact_id)
        _ensure_contact_visible(visible_user_ids, contact, contact_id)

        lines = await self._load_lines(cur, tenant_id, contact["id"])
        company = await self._load_company(cur, tenant_id)

        return _DocumentContext(
            contact=dict(contact),
            lines=lines,
            company=company,
            today=datetime.now(timezone.utc).date(),
        )

    @staticmethod
    async def _load_lines(
        cur: AsyncCursor,
        tenant_id: str,
        contact_id: UUID,
    ) -> tuple[ContactProductLine, ...]:
        """The lead's lines, in the order the quote was typed."""
        await cur.execute(
            f"SELECT {_LINE_COLUMNS} FROM {_LINES_TABLE} "
            "WHERE tenant_id = %s AND contact_id = %s::uuid "
            "ORDER BY position",
            (tenant_id, str(contact_id)),
        )
        return tuple(_to_line(dict(row)) for row in await cur.fetchall())

    async def _load_company(self, cur: AsyncCursor, tenant_id: str) -> ProposalCompany:
        """The tenant identity the header prints, with the logo already signed."""
        await cur.execute(
            f"SELECT {_COMPANY_COLUMNS} FROM {_COMPANY_TABLE} "
            "WHERE tenant_id = %s LIMIT 1",
            (tenant_id,),
        )
        row = await cur.fetchone()
        if row is None:
            # A tenant may quote before it ever saves a profile; the document
            # still renders, with its own name filled in by the drawer.
            return ProposalCompany(name="", currency=DEFAULT_PROPOSAL_CURRENCY)

        logo_url = await company_logo_url(row["logo_url"], tenant_id=tenant_id)
        return ProposalCompany(
            name=row["name"] or "",
            currency=str(row["currency"] or DEFAULT_PROPOSAL_CURRENCY).upper(),
            logo_url=logo_url,
            legal_name=row["legal_name"],
            email=row["email"],
            phone=row["phone"],
            website=row["website"],
            address=row["address"],
        )

    @staticmethod
    async def _read_row(
        cur: AsyncCursor,
        tenant_id: str,
        contact_id: UUID | str,
    ) -> Optional[Mapping[str, Any]]:
        """The stored header of one lead's document, when it exists."""
        await cur.execute(
            f"SELECT {_COLUMNS} FROM {_TABLE} "
            "WHERE tenant_id = %s AND contact_id = %s::uuid",
            (tenant_id, str(contact_id)),
        )
        row = await cur.fetchone()
        return None if row is None else dict(row)


_contact_proposal_service: Optional[ContactProposalService] = None


def get_contact_proposal_service() -> ContactProposalService:
    """Return the proposal service singleton."""
    global _contact_proposal_service
    if _contact_proposal_service is None:
        _contact_proposal_service = ContactProposalService()
    return _contact_proposal_service

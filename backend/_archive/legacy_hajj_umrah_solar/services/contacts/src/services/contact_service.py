"""Business logic for a tenant's contacts (leads).

One service owns the whole aggregate, because a contact and its product lines
are written together: the money summary on ``contacts`` is derived from the rows
in ``contact_products``, so splitting the two across services would let the two
drift apart.

The service owns the transaction boundary the same way ``products`` and
``settings`` do: one ``get_db_connection`` per call and one explicit ``commit()``;
the pool wrapper rolls back when the block raises.

Two lifecycle stamps are maintained here rather than by the caller because they
are transitions, not values a client may set:

* ``sale_at``   - stamped when the lead *enters* the sale stage: the one the
  tenant flagged with ``lead_pipeline_stages.is_sale_stage``, or the one simply
  named "Sale", which is how most tenants mark it. Cleared when it leaves one,
  and left alone when the stage does not change - so re-saving a won lead does
  not rewrite the day the deal closed.
* ``closed_at`` - stamped when ``status`` becomes ``closed`` and cleared on
  reopen. The table CHECKs that the two agree, so "how many leads closed in
  October" stays a single indexed range scan.
"""

from __future__ import annotations

from datetime import datetime, timezone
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
from backend.services.contacts.src.domain.constants import (
    ALL_PRODUCTS_SCOPE,
    ASSIGNABLE_PRODUCTS,
    ASSIGNABLE_ROLE,
    CONTACT_SORT_COLUMNS,
    DEFAULT_SORT_COLUMN,
    MONEY_QUANTUM,
    PERCENT_QUANTUM,
    SALE_STAGE_NAME,
    ContactStatus,
)
from backend.services.contacts.src.domain.models import (
    Contact,
    ContactInput,
    ContactPage,
    ContactPricing,
    ContactProductLine,
    ContactQuery,
)
from backend.services.contacts.src.events.contact_events import publish_lead_assigned

logger = get_logger(__name__)

_CONTACTS_TABLE = "contacts"
_LINES_TABLE = "contact_products"
# Read-only join target owned by the settings service; this service needs the
# flag, not the stage's name, so it reads the table instead of calling over HTTP.
_STAGES_TABLE = "lead_pipeline_stages"
_USERS_TABLE = "users"
# Where the round robin stopped, one row per (tenant, product scope).
_ASSIGNMENT_CURSORS_TABLE = "lead_assignment_cursors"

_CONTACT_COLUMNS = (
    "id, name, email, phone, company, city, address, source, status, owner, "
    "assigned_user_id, stage_id, tags, notes, follow_up_at, last_contacted_at, "
    "sale_at, closed_at, total_price, discount_percent, discount_amount, "
    "gst_percent, gst_amount, final_price, created_at, updated_at"
)

_LINE_COLUMNS = (
    "id, contact_id, product_type, product_id, ecommerce_product_id, name, "
    "quantity, unit_price, line_total"
)

# The two partial unique indexes from the migration. Reporting which column
# collided is the whole point of telling the user "this phone is already taken".
_UNIQUE_CONFLICTS: dict[str, tuple[str, str]] = {
    "uq_contacts_tenant_email": ("A contact with this email already exists", "email"),
    "uq_contacts_tenant_phone": ("A contact with this phone already exists", "phone"),
}


# --- money ------------------------------------------------------------------


def _money(value: Decimal) -> Decimal:
    """Quantize to the two decimals ``numeric(14,2)`` stores."""
    return value.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _percent(value: Decimal) -> Decimal:
    """Clamp to 0..100 and quantize to ``numeric(5,2)``."""
    clamped = min(Decimal("100"), max(Decimal("0"), value))
    return clamped.quantize(PERCENT_QUANTUM, rounding=ROUND_HALF_UP)


def compute_pricing(
    lines: Sequence[ContactProductLine],
    discount_percent: Optional[Decimal],
    gst_percent: Optional[Decimal],
) -> ContactPricing:
    """Reproduce the form's money maths, in the form's order.

    ``total = sum of lines``, the discount comes off that total, GST is charged
    on what is left, and the final price is that plus GST. Each step is rounded
    to two decimals, exactly like ``pricing.ts``, so the drawer and the stored
    row can never disagree by a cent.
    """
    discount = _percent(discount_percent if discount_percent is not None else Decimal("0"))
    gst = _percent(gst_percent if gst_percent is not None else Decimal("0"))

    total = _money(sum((line.line_total for line in lines), Decimal("0")))
    discount_amount = _money(total * discount / Decimal("100"))
    net_price = _money(total - discount_amount)
    gst_amount = _money(net_price * gst / Decimal("100"))

    return ContactPricing(
        total_price=total,
        discount_percent=discount,
        discount_amount=discount_amount,
        gst_percent=gst,
        gst_amount=gst_amount,
        final_price=_money(net_price + gst_amount),
    )


# --- small helpers ----------------------------------------------------------


def _clean_text(value: Optional[str]) -> Optional[str]:
    """Trim, and treat whitespace-only input as absent (the columns CHECK that)."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _like_pattern(term: str) -> str:
    """Escape LIKE wildcards so searching for ``50%`` matches the literal text."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# --- round robin ------------------------------------------------------------


def assignment_scope(lines: Optional[Sequence[ContactProductLine]]) -> str:
    """The rotation bucket a captured lead competes in.

    A WhatsApp lead is captured before anybody knows what it is about, so it
    joins the shared pool (``all``). Once the chatbot classifies the enquiry the
    same call carries product lines, and the first routable one decides which
    specialists rotate. A ``custom`` or ``ecommerce`` line is skipped on purpose:
    no team member is tagged with those.
    """
    for line in lines or ():
        if line.product_type in ASSIGNABLE_PRODUCTS:
            return line.product_type
    return ALL_PRODUCTS_SCOPE


def next_candidate_index(count: int, current: int) -> int:
    """Position of the user after ``current`` in a ring of ``count`` candidates.

    ``current`` is -1 when the rotation has not started yet or when the last
    assignee has left the pool (deactivated, reassigned, deleted), which simply
    restarts at the first candidate rather than skipping a lead.
    """
    if count <= 0:
        raise ValueError("A round robin needs at least one candidate")
    if current < 0:
        return 0
    return (current + 1) % count


def _constraint_name(exc: Exception) -> Optional[str]:
    diag = getattr(exc, "diag", None)
    return getattr(diag, "constraint_name", None) if diag is not None else None


def _not_found(contact_id: UUID | str) -> BusinessLogicException:
    return BusinessLogicException(
        "Contact not found",
        error_code=ErrorCode.RESOURCE_NOT_FOUND,
        details={"id": str(contact_id)},
    )


def _raise_db_error(exc: Exception, *, context: str) -> NoReturn:
    """Translate a driver error into the exception type the API maps."""
    if isinstance(exc, psycopg_errors.UniqueViolation):
        message, field = _UNIQUE_CONFLICTS.get(
            _constraint_name(exc) or "",
            ("This contact already exists", "email"),
        )
        raise BusinessLogicException(
            message,
            error_code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            details={"field": field},
        ) from exc

    if isinstance(exc, psycopg_errors.ForeignKeyViolation):
        raise ValidationException(
            "That pipeline stage or team member no longer exists",
            details={"constraint": _constraint_name(exc)},
        ) from exc

    if isinstance(exc, psycopg_errors.CheckViolation):
        raise ValidationException(
            "One of the values is not allowed",
            details={"constraint": _constraint_name(exc)},
        ) from exc

    raise DatabaseException(f"{context} failed") from exc


async def _notify_assignee(
    tenant_id: str,
    contact: Contact,
    *,
    actor_id: Optional[UUID | str] = None,
    previous_owner: bool = False,
) -> None:
    """Tell the new assignee their lead arrived, without failing the write.

    A lead saved by the person it belongs to (an agent creating their own
    contact) is not news, and an unassigned lead has nobody to tell.
    """
    assignee = contact.assigned_user_id
    if assignee is None:
        return
    if actor_id is not None and str(actor_id) == str(assignee):
        return

    try:
        await publish_lead_assigned(tenant_id, contact, previous_owner=previous_owner)
    except Exception:  # noqa: BLE001 - a notification must never fail the write
        logger.exception(
            "contacts.notification.lead_assigned_failed tenant=%s lead=%s",
            tenant_id,
            contact.id,
        )


def _to_line(row: Mapping[str, Any]) -> ContactProductLine:
    """Map a ``contact_products`` row onto its frozen domain object."""
    return ContactProductLine(
        id=row["id"],
        product_type=row["product_type"],
        product_id=row["product_id"],
        ecommerce_product_id=row["ecommerce_product_id"],
        name=row["name"],
        quantity=row["quantity"],
        unit_price=row["unit_price"],
    )


def _to_contact(
    row: Mapping[str, Any],
    lines: Sequence[ContactProductLine],
) -> Contact:
    """Map a ``contacts`` row plus its lines onto the frozen domain object."""
    return Contact(
        id=row["id"],
        name=row["name"],
        email=row["email"],
        phone=row["phone"],
        company=row["company"],
        city=row["city"],
        address=row["address"],
        source=row["source"],
        status=row["status"],
        owner=row["owner"],
        assigned_user_id=row["assigned_user_id"],
        tags=tuple(row["tags"] or ()),
        notes=row["notes"],
        last_contacted_at=row["last_contacted_at"],
        stage_id=row["stage_id"],
        follow_up_at=row["follow_up_at"],
        sale_at=row["sale_at"],
        closed_at=row["closed_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        pricing=ContactPricing(
            total_price=row["total_price"],
            discount_percent=row["discount_percent"],
            discount_amount=row["discount_amount"],
            gst_percent=row["gst_percent"],
            gst_amount=row["gst_amount"],
            final_price=row["final_price"],
        ),
        products=tuple(lines),
    )


def _filters(query: ContactQuery) -> tuple[str, list[Any]]:
    """Build the shared WHERE clause for the count and the page."""
    clauses = ["tenant_id = %s", "deleted_at IS NULL"]
    params: list[Any] = [query.tenant_id]

    # Role visibility first, so no later filter can widen it: an assignee id the
    # caller may not see simply matches nothing.
    if query.visible_user_ids is not None:
        visible_ids = [str(user_id) for user_id in query.visible_user_ids]
        if visible_ids:
            clauses.append("assigned_user_id = ANY(%s::uuid[])")
            params.append(visible_ids)
        else:
            clauses.append("FALSE")
    if query.status:
        clauses.append("status = %s")
        params.append(query.status)
    if query.source:
        clauses.append("source = %s")
        params.append(query.source)
    if query.stage_id:
        clauses.append("stage_id = %s::uuid")
        params.append(str(query.stage_id))
    if query.assigned_user_id:
        clauses.append("assigned_user_id = %s::uuid")
        params.append(str(query.assigned_user_id))
    if query.search:
        pattern = _like_pattern(query.search)
        clauses.append(
            "(name ILIKE %s OR company ILIKE %s OR email ILIKE %s OR phone ILIKE %s "
            "OR EXISTS (SELECT 1 FROM unnest(tags) AS tag WHERE tag ILIKE %s))"
        )
        params.extend([pattern] * 5)

    return " AND ".join(clauses), params


def _ensure_visible(
    visible_user_ids: Optional[tuple[UUID, ...]],
    assigned_user_id: Optional[UUID],
    contact_id: UUID | str,
) -> None:
    """Raise 404 when the caller's role may not read this lead.

    A lead outside the caller's scope is reported as missing rather than
    forbidden: the id may belong to another team, and telling the caller it
    exists would leak the rest of the tenant's pipeline.
    """
    if visible_user_ids is None:
        return
    if assigned_user_id is not None and assigned_user_id in set(visible_user_ids):
        return
    raise _not_found(contact_id)


def _scope_param(visible_user_ids: Optional[tuple[UUID, ...]]) -> Optional[list[str]]:
    """Bind a visibility tuple as a ``uuid[]`` parameter; ``None`` keeps it open."""
    if visible_user_ids is None:
        return None
    return [str(user_id) for user_id in visible_user_ids]


class ContactService:
    """Read and write the contacts of one tenant."""


    async def list_contacts(self, query: ContactQuery) -> ContactPage:
        """Return one page of contacts, newest contact first by default."""
        sort_key = (query.sort or DEFAULT_SORT_COLUMN).strip().lower()
        sort_column = CONTACT_SORT_COLUMNS.get(sort_key, DEFAULT_SORT_COLUMN)
        direction = "asc" if (query.order or "").strip().lower() == "asc" else "desc"
        where, params = _filters(query)

        try:
            async with get_db_connection(query.tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"SELECT COUNT(*) AS total FROM {_CONTACTS_TABLE} WHERE {where}",
                        params,
                    )
                    total_row = await cur.fetchone()
                    total = int(total_row["total"]) if total_row else 0
                    if total == 0:
                        return ContactPage(items=(), total=0)

                    offset = (query.page - 1) * query.page_size
                    await cur.execute(
                        f"SELECT {_CONTACT_COLUMNS} FROM {_CONTACTS_TABLE} "
                        f"WHERE {where} "
                        # NULLS LAST keeps leads with no follow-up or no quote out
                        # of the top of an ascending sort.
                        f"ORDER BY {sort_column} {direction} NULLS LAST, created_at DESC "
                        "LIMIT %s OFFSET %s",
                        [*params, query.page_size, offset],
                    )
                    rows = [dict(row) for row in await cur.fetchall()]
                    lines = await self._load_lines(cur, query.tenant_id, [row["id"] for row in rows])
        except Exception as exc:  # noqa: BLE001 - translated below
            logger.error(
                "Error listing contacts tenant_id=%s: %s",
                query.tenant_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException("Loading contacts failed") from exc

        return ContactPage(
            items=tuple(_to_contact(row, lines.get(row["id"], ())) for row in rows),
            total=total,
        )

    async def get_contact(
        self,
        tenant_id: str,
        contact_id: UUID | str,
        visible_user_ids: Optional[tuple[UUID, ...]] = None,
    ) -> Contact:
        """Return one contact with its lines, if the caller may read it."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    contact = await self._read(cur, tenant_id, contact_id)
                    _ensure_visible(visible_user_ids, contact.assigned_user_id, contact_id)
                    return contact
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            logger.error(
                "Error loading contact %s tenant_id=%s: %s",
                contact_id,
                tenant_id,
                exc,
                exc_info=True,
            )
            raise DatabaseException("Loading the contact failed") from exc

    async def create_contact(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        data: ContactInput,
    ) -> Contact:
        """Insert a lead and its product lines in one transaction."""
        name = _clean_text(data.name)
        if not name:
            raise ValidationException("A contact needs a name", field="name")
        source = _clean_text(data.source)
        if not source:
            raise ValidationException("A contact needs a source", field="source")

        status = data.status or ContactStatus.OPEN.value
        lines = data.products or ()
        pricing = compute_pricing(lines, data.discount_percent, data.gst_percent)
        now = datetime.now(timezone.utc)

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    assigned_user_id = data.assigned_user_id
                    if assigned_user_id is None and data.auto_assign:
                        # Automated capture: the lead picks its own owner from
                        # the sales users rotating for this product.
                        picked = await self._assign_round_robin(
                            cur,
                            tenant_id,
                            assignment_scope(lines),
                        )
                        if picked is not None:
                            assigned_user_id = picked
                    owner = await self._resolve_owner(
                        cur,
                        tenant_id,
                        assigned_user_id,
                        None if assigned_user_id is not None else data.owner,
                    )
                    sale_at = None
                    if data.stage_id is not None:
                        if await self._stage_is_sale(cur, tenant_id, data.stage_id):
                            sale_at = now

                    await cur.execute(
                        f"""
                        INSERT INTO {_CONTACTS_TABLE} (
                            tenant_id, name, email, phone, company, city, address,
                            source, status, owner, assigned_user_id, stage_id,
                            tags, notes, follow_up_at, last_contacted_at,
                            sale_at, closed_at, total_price, discount_percent,
                            discount_amount, gst_percent, gst_amount, final_price,
                            created_by, updated_by
                        )
                        VALUES (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                        )
                        RETURNING id
                        """,
                        (
                            tenant_id,
                            name,
                            _clean_text(data.email),
                            _clean_text(data.phone),
                            _clean_text(data.company),
                            _clean_text(data.city),
                            _clean_text(data.address),
                            source,
                            status,
                            owner,
                            assigned_user_id,
                            data.stage_id,
                            list(data.tags or ()),
                            _clean_text(data.notes),
                            data.follow_up_at,
                            now,
                            sale_at,
                            now if status == ContactStatus.CLOSED.value else None,
                            pricing.total_price,
                            pricing.discount_percent,
                            pricing.discount_amount,
                            pricing.gst_percent,
                            pricing.gst_amount,
                            pricing.final_price,
                            actor_id,
                            actor_id,
                        ),
                    )
                    inserted = await cur.fetchone()
                    if inserted is None:
                        raise DatabaseException("Creating the contact returned no row")

                    contact_id = inserted["id"]
                    await self._write_lines(cur, tenant_id, contact_id, actor_id, lines)
                    contact = await self._read(cur, tenant_id, contact_id)
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            _raise_db_error(exc, context="Creating the contact")

        await _notify_assignee(tenant_id, contact, actor_id=actor_id)
        return contact

    async def update_contact(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        contact_id: UUID | str,
        data: ContactInput,
        visible_user_ids: Optional[tuple[UUID, ...]] = None,
    ) -> Contact:
        """Replace a lead's editable fields, re-deriving its money summary.

        The row is locked for the read-modify-write, so two concurrent moves of
        the same card cannot both decide they are the one entering a sale stage.
        """
        now = datetime.now(timezone.utc)
        previous_assignee: Optional[str] = None

        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"SELECT {_CONTACT_COLUMNS} FROM {_CONTACTS_TABLE} "
                        "WHERE tenant_id = %s AND id = %s::uuid AND deleted_at IS NULL "
                        "FOR UPDATE",
                        (tenant_id, str(contact_id)),
                    )
                    existing_row = await cur.fetchone()
                    if existing_row is None:
                        raise _not_found(contact_id)
                    existing = dict(existing_row)
                    _ensure_visible(visible_user_ids, existing["assigned_user_id"], contact_id)
                    previous_assignee = (
                        str(existing["assigned_user_id"])
                        if existing["assigned_user_id"]
                        else None
                    )
                    existing_lines = (
                        await self._load_lines(cur, tenant_id, [existing["id"]])
                    ).get(existing["id"], ())

                    values = await self._patch_values(
                        cur,
                        tenant_id,
                        existing,
                        existing_lines,
                        data,
                        actor_id,
                        now,
                    )
                    assignments = [f"{column} = %s" for column in values]
                    assignments.append("updated_at = now()")
                    await cur.execute(
                        f"UPDATE {_CONTACTS_TABLE} SET {', '.join(assignments)} "
                        "WHERE tenant_id = %s AND id = %s::uuid",
                        [*values.values(), tenant_id, str(contact_id)],
                    )

                    if data.products is not None:
                        await self._write_lines(
                            cur,
                            tenant_id,
                            existing["id"],
                            actor_id,
                            data.products,
                        )

                    contact = await self._read(cur, tenant_id, existing["id"])
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            _raise_db_error(exc, context="Updating the contact")

        # Only a handover is notified: re-saving a lead whose owner did not move
        # (a stage change, a note edit) must not ping the assignee again.
        if str(contact.assigned_user_id or "") != (previous_assignee or ""):
            await _notify_assignee(
                tenant_id,
                contact,
                actor_id=actor_id,
                previous_owner=previous_assignee is not None,
            )
        return contact

    async def delete_contact(
        self,
        tenant_id: str,
        actor_id: Optional[UUID | str],
        contact_id: UUID | str,
        visible_user_ids: Optional[tuple[UUID, ...]] = None,
    ) -> None:
        """Soft delete a lead, which frees its email and phone for reuse."""
        try:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        f"UPDATE {_CONTACTS_TABLE} "
                        "SET deleted_at = now(), updated_by = %s, updated_at = now() "
                        "WHERE tenant_id = %s AND id = %s::uuid AND deleted_at IS NULL "
                        "AND (%s::uuid[] IS NULL OR assigned_user_id = ANY(%s::uuid[])) "
                        "RETURNING id",
                        (
                            actor_id,
                            tenant_id,
                            str(contact_id),
                            _scope_param(visible_user_ids),
                            _scope_param(visible_user_ids),
                        ),
                    )
                    row = await cur.fetchone()
                await conn.commit()
        except HUPlatformException:
            raise
        except Exception as exc:  # noqa: BLE001 - translated below
            _raise_db_error(exc, context="Deleting the contact")

        if row is None:
            raise _not_found(contact_id)

    # --- statement helpers ---------------------------------------------------

    async def _patch_values(
        self,
        cur: AsyncCursor,
        tenant_id: str,
        existing: Mapping[str, Any],
        existing_lines: Sequence[ContactProductLine],
        data: ContactInput,
        actor_id: Optional[UUID | str],
        now: datetime,
    ) -> dict[str, Any]:
        """The column values an update writes, with the two lifecycle stamps resolved."""
        name = _clean_text(data.name) if data.name is not None else existing["name"]
        if not name:
            raise ValidationException("A contact needs a name", field="name")
        source = _clean_text(data.source) if data.source is not None else existing["source"]
        if not source:
            raise ValidationException("A contact needs a source", field="source")

        status = data.status or existing["status"]
        if status == ContactStatus.CLOSED.value:
            # Keep the original close date: reopening and closing again must not
            # move a lead into a later reporting period.
            closed_at = existing["closed_at"] or now
        else:
            closed_at = None

        if data.stage_id is not None:
            new_stage = data.stage_id
            is_sale_stage: Optional[bool] = await self._stage_is_sale(
                cur,
                tenant_id,
                new_stage,
            )
        else:
            new_stage = existing["stage_id"]
            is_sale_stage = None

        if new_stage is None:
            sale_at = None
        elif is_sale_stage is None:
            # The stage did not change, so neither does the sale stamp.
            sale_at = existing["sale_at"]
        elif is_sale_stage:
            sale_at = existing["sale_at"] or now
        else:
            sale_at = None

        assigned_user_id = (
            data.assigned_user_id
            if data.assigned_user_id is not None
            else existing["assigned_user_id"]
        )
        if data.assigned_user_id is not None:
            owner = await self._resolve_owner(cur, tenant_id, data.assigned_user_id, None)
        else:
            owner = _clean_text(data.owner) or existing["owner"]

        lines = data.products if data.products is not None else existing_lines
        discount_percent = (
            data.discount_percent
            if data.discount_percent is not None
            else existing["discount_percent"]
        )
        gst_percent = (
            data.gst_percent if data.gst_percent is not None else existing["gst_percent"]
        )
        pricing = compute_pricing(lines, discount_percent, gst_percent)

        tags = data.tags if data.tags is not None else tuple(existing["tags"] or ())

        return {
            # The drawer owns these outright, so an omitted field clears it.
            "name": name,
            "email": _clean_text(data.email),
            "phone": _clean_text(data.phone),
            "company": _clean_text(data.company),
            "city": _clean_text(data.city),
            "address": _clean_text(data.address),
            "source": source,
            "status": status,
            "owner": owner,
            "notes": _clean_text(data.notes),
            "follow_up_at": data.follow_up_at,
            "tags": list(tags),
            # These keep their stored value when the payload omits them.
            "assigned_user_id": assigned_user_id,
            "stage_id": new_stage,
            "sale_at": sale_at,
            "closed_at": closed_at,
            "total_price": pricing.total_price,
            "discount_percent": pricing.discount_percent,
            "discount_amount": pricing.discount_amount,
            "gst_percent": pricing.gst_percent,
            "gst_amount": pricing.gst_amount,
            "final_price": pricing.final_price,
            "updated_by": actor_id,
        }

    async def _read(
        self,
        cur: AsyncCursor,
        tenant_id: str,
        contact_id: UUID | str,
    ) -> Contact:
        """Load one live contact and its lines inside an open cursor."""
        await cur.execute(
            f"SELECT {_CONTACT_COLUMNS} FROM {_CONTACTS_TABLE} "
            "WHERE tenant_id = %s AND id = %s::uuid AND deleted_at IS NULL",
            (tenant_id, str(contact_id)),
        )
        row = await cur.fetchone()
        if row is None:
            raise _not_found(contact_id)

        lines = (await self._load_lines(cur, tenant_id, [row["id"]])).get(row["id"], ())
        return _to_contact(dict(row), lines)

    @staticmethod
    async def _load_lines(
        cur: AsyncCursor,
        tenant_id: str,
        contact_ids: Sequence[UUID],
    ) -> dict[UUID, tuple[ContactProductLine, ...]]:
        """Return ``{contact_id: lines}`` for a page in one query."""
        ids = [str(contact_id) for contact_id in contact_ids]
        if not ids:
            return {}

        await cur.execute(
            f"SELECT {_LINE_COLUMNS} FROM {_LINES_TABLE} "
            "WHERE tenant_id = %s AND contact_id = ANY(%s::uuid[]) "
            "ORDER BY contact_id, position",
            (tenant_id, ids),
        )

        grouped: dict[UUID, list[ContactProductLine]] = {}
        for row in await cur.fetchall():
            grouped.setdefault(row["contact_id"], []).append(_to_line(dict(row)))
        return {key: tuple(value) for key, value in grouped.items()}

    @staticmethod
    async def _write_lines(
        cur: AsyncCursor,
        tenant_id: str,
        contact_id: UUID,
        actor_id: Optional[UUID | str],
        lines: Sequence[ContactProductLine],
    ) -> None:
        """Replace a contact's lines as a whole; the array position is the order."""
        await cur.execute(
            f"DELETE FROM {_LINES_TABLE} WHERE tenant_id = %s AND contact_id = %s::uuid",
            (tenant_id, str(contact_id)),
        )
        if not lines:
            return

        await cur.executemany(
            f"""
            INSERT INTO {_LINES_TABLE} (
                tenant_id, contact_id, position, product_type, product_id,
                ecommerce_product_id, name, quantity, unit_price, line_total,
                created_by, updated_by
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    tenant_id,
                    contact_id,
                    position,
                    line.product_type,
                    line.product_id,
                    line.ecommerce_product_id,
                    line.name,
                    line.quantity,
                    line.unit_price,
                    line.line_total,
                    actor_id,
                    actor_id,
                )
                for position, line in enumerate(lines)
            ],
        )

    @staticmethod
    async def _assign_round_robin(
        cur: AsyncCursor,
        tenant_id: str,
        scope: str,
    ) -> Optional[UUID]:
        """Hand the lead to the next sales user for ``scope``.

        The pool is the active sales users tagged with that product category.
        Two fallbacks keep a captured lead from going unassigned: a category
        nobody specialises in drops to the shared pool, and a shared pool with no
        untagged user drops to every active sales user. The cursor row is locked
        for the read-modify-write, so two first messages arriving together
        cannot both pick the same person.

        Returns ``None`` when the tenant has no sales user at all; the caller
        then keeps the plain-text owner fallback.
        """
        candidates, cursor_scope = await ContactService._resolve_pool(
            cur,
            tenant_id,
            scope,
        )
        if not candidates:
            return None

        await cur.execute(
            f"INSERT INTO {_ASSIGNMENT_CURSORS_TABLE} (tenant_id, scope) "
            "VALUES (%s, %s) ON CONFLICT (tenant_id, scope) DO NOTHING",
            (tenant_id, cursor_scope),
        )
        await cur.execute(
            f"SELECT last_assigned_user_id FROM {_ASSIGNMENT_CURSORS_TABLE} "
            "WHERE tenant_id = %s AND scope = %s FOR UPDATE",
            (tenant_id, cursor_scope),
        )
        cursor_row = await cur.fetchone()
        last_user_id = cursor_row["last_assigned_user_id"] if cursor_row else None

        candidate_ids = [candidate for candidate in candidates]
        current = candidate_ids.index(last_user_id) if last_user_id in candidate_ids else -1
        picked = candidate_ids[next_candidate_index(len(candidate_ids), current)]

        await cur.execute(
            f"UPDATE {_ASSIGNMENT_CURSORS_TABLE} "
            "SET last_assigned_user_id = %s, last_assigned_at = now(), "
            "updated_at = now() "
            "WHERE tenant_id = %s AND scope = %s",
            (picked, tenant_id, cursor_scope),
        )
        logger.info(
            "contacts.assignment.round_robin tenant=%s scope=%s user=%s pool=%s",
            tenant_id,
            cursor_scope,
            picked,
            len(candidate_ids),
        )
        return picked

    @staticmethod
    async def _resolve_pool(
        cur: AsyncCursor,
        tenant_id: str,
        scope: str,
    ) -> tuple[list[UUID], str]:
        """The users a lead in ``scope`` rotates over, and the cursor it uses.

        Three tiers, each one wider than the last, so a captured lead is never
        silently dropped:

        1. the sales users tagged with that product category;
        2. the untagged users, i.e. the general pool - also the whole answer for
           a lead whose product is still unknown, which is exactly the case of a
           tenant that tags nobody;
        3. every active sales user, reached only when the tenant tagged the whole
           team, since a lead nobody claims would otherwise go unworked.

        Tiers 2 and 3 are the same set of people as each other only for tier 2's
        scope, which is why the cursor scope is returned alongside the pool: a
        rotation that fell through to the general pool must advance the general
        pool's cursor, not the category's.
        """
        if scope != ALL_PRODUCTS_SCOPE:
            tagged = await ContactService._assignment_candidates(
                cur,
                tenant_id,
                scope=scope,
            )
            if tagged:
                return tagged, scope

        general = await ContactService._assignment_candidates(
            cur,
            tenant_id,
            untagged=True,
        )
        if general:
            return general, ALL_PRODUCTS_SCOPE

        everyone = await ContactService._assignment_candidates(cur, tenant_id)
        return everyone, ALL_PRODUCTS_SCOPE

    @staticmethod
    async def _assignment_candidates(
        cur: AsyncCursor,
        tenant_id: str,
        *,
        scope: Optional[str] = None,
        untagged: bool = False,
    ) -> list[UUID]:
        """Active sales users matching one tier of the pool, in rotation order.

        ``created_at`` then ``id`` makes the order deterministic, so the same
        pool always rotates in the same direction whatever order the planner
        returns the rows in.
        """
        clauses = [
            "u.tenant_id = %s",
            "u.status = 'active'",
            "u.role::text = %s",
        ]
        params: list[Any] = [tenant_id, ASSIGNABLE_ROLE]
        if scope is not None:
            clauses.append("%s = ANY(u.assignment_products)")
            params.append(scope)
        elif untagged:
            clauses.append("cardinality(u.assignment_products) = 0")

        await cur.execute(
            f"SELECT u.id FROM {_USERS_TABLE} u "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY u.created_at ASC, u.id ASC",
            params,
        )
        rows = await cur.fetchall()
        return [row["id"] for row in rows]

    @staticmethod
    async def _resolve_owner(
        cur: AsyncCursor,
        tenant_id: str,
        assigned_user_id: Optional[UUID],
        fallback_name: Optional[str],
    ) -> str:
        """Keep ``contacts.owner`` in step with the assignee.

        The column is what the table and the board card print, so it is resolved
        from the team member rather than trusted from the browser: that way a
        renamed user never leaves stale names behind, and a client cannot label a
        lead with an arbitrary string.
        """
        if assigned_user_id is None:
            name = _clean_text(fallback_name)
            if not name:
                raise ValidationException(
                    "Assign this lead to a team member",
                    field="assigned_user_id",
                )
            return name

        await cur.execute(
            f"SELECT COALESCE(NULLIF(btrim(name), ''), email) AS label "
            f"FROM {_USERS_TABLE} WHERE tenant_id = %s AND id = %s::uuid",
            (tenant_id, str(assigned_user_id)),
        )
        row = await cur.fetchone()
        label = _clean_text(row["label"]) if row else None
        if not label:
            raise ValidationException(
                "That team member does not exist in this workspace",
                field="assigned_user_id",
            )
        return label

    @staticmethod
    async def _stage_is_sale(
        cur: AsyncCursor,
        tenant_id: str,
        stage_id: UUID,
    ) -> bool:
        """Whether the stage is the sale stage, raising if it is unknown.

        A stage qualifies two ways: the tenant's ``is_sale_stage`` toggle, or the
        name "Sale" itself. The name has to count because a tenant builds its
        pipeline as a list of labels and never touches the trophy toggle in
        Settings - without it a deal parked in "Sale" keeps ``sale_at`` null and
        the sales reports miss it. The dashboard resolves the sale stage in the
        same order, so the two sides cannot disagree about what "sold" means.
        """
        await cur.execute(
            f"SELECT name, is_sale_stage FROM {_STAGES_TABLE} "
            "WHERE tenant_id = %s AND id = %s::uuid",
            (tenant_id, str(stage_id)),
        )
        row = await cur.fetchone()
        if row is None:
            raise ValidationException(
                "That pipeline stage does not exist in this workspace",
                field="stage_id",
            )
        if row["is_sale_stage"]:
            return True
        return str(row["name"] or "").strip().lower() == SALE_STAGE_NAME


_contact_service: Optional[ContactService] = None


def get_contact_service() -> ContactService:
    """Return the contact service singleton."""
    global _contact_service
    if _contact_service is None:
        _contact_service = ContactService()
    return _contact_service

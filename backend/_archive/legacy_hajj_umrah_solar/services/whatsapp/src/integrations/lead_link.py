"""Resolve the CRM lead behind a WhatsApp thread.

Gupshup delivers a phone number and, usually, the customer's WhatsApp profile
name - never a CRM id. The Team Inbox still has to show that thread and reply
from it, and the lead is what notes, documents, the pipeline stage and the
WhatsApp history hang off, so the first message from an unknown number creates
a lead and every later message reuses it.

Matching is by phone because that is the only stable identity WhatsApp gives
us. The trailing-ten-digit fallback catches the same customer entered locally
as ``03001234567`` while WhatsApp reports ``923001234567``.
"""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from backend.libs.common.exceptions import BusinessLogicException, ErrorCode
from backend.libs.common.logging import get_logger
from backend.libs.db.connection import get_db_connection
from backend.services.contacts.src.domain.constants import ContactStatus
from backend.services.contacts.src.domain.models import ContactInput
from backend.services.contacts.src.services.contact_service import get_contact_service

logger = get_logger(__name__)

# ``contacts.source`` is free text holding the tenant's own source option name,
# so this is the label a tenant would pick for WhatsApp-captured leads.
WHATSAPP_SOURCE = "WhatsApp"

# ``contacts.owner`` is NOT NULL and the contacts service refuses a lead with no
# assignee unless a fallback label is supplied. A first WhatsApp message carries
# no product yet, so the lead asks the contacts service for the next user in the
# shared round robin; this label is what is left when the tenant has no active
# sales user to hand it to.
UNASSIGNED_OWNER = "Unassigned"

# ``contacts.name`` is varchar(80).
_NAME_MAX_LENGTH = 80

_AUTO_CREATED_NOTE = "Created automatically from the first WhatsApp message."

# ``phone_normalized`` is the stored digits-only generated column; the exact
# match is preferred, the suffix match only catches a country-code difference.
_LOOKUP_SQL = """
    SELECT id
    FROM contacts
    WHERE tenant_id = %s
      AND deleted_at IS NULL
      AND phone_normalized IS NOT NULL
      AND (
            phone_normalized = %s
         OR (length(%s) > 10 AND right(phone_normalized, 10) = right(%s, 10))
      )
    ORDER BY (phone_normalized = %s) DESC, created_at ASC
    LIMIT 1
"""


def _digits(value: Optional[str]) -> str:
    """Keep the digits only, the way ``contacts.phone_normalized`` does."""
    return "".join(char for char in (value or "") if char.isdigit())


def _lead_name(display_name: Optional[str], phone: str) -> str:
    """The WhatsApp profile name, or a readable stand-in when it is absent."""
    candidate = (display_name or "").strip()
    if candidate and candidate.lower() != "unknown":
        return candidate[:_NAME_MAX_LENGTH]
    return f"WhatsApp {phone}"[:_NAME_MAX_LENGTH]


async def find_lead_id(tenant_id: str, phone_number: str) -> Optional[UUID]:
    """Return the lead already stored for this number, if any."""
    digits = _digits(phone_number)
    if not digits:
        return None

    async with get_db_connection(tenant_id) as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                _LOOKUP_SQL, (tenant_id, digits, digits, digits, digits)
            )
            row = await cur.fetchone()
    return row["id"] if row else None


async def ensure_lead_for_whatsapp_customer(
    *,
    tenant_id: str,
    phone_number: str,
    display_name: Optional[str] = None,
) -> Optional[UUID]:
    """Return the lead for this number, creating one on first contact.

    Returns ``None`` when the number carries no digits or when the lead could
    not be created: the message itself must still reach the inbox, so the
    caller treats a missing lead as "not linked yet" rather than an error.
    """
    digits = _digits(phone_number)
    if not digits:
        logger.warning(
            "whatsapp.lead_link.missing_phone tenant=%s raw_phone=%r",
            tenant_id,
            phone_number,
        )
        return None

    existing = await find_lead_id(tenant_id, digits)
    if existing is not None:
        return existing

    try:
        contact = await get_contact_service().create_contact(
            tenant_id,
            None,
            ContactInput(
                name=_lead_name(display_name, digits),
                phone=digits,
                source=WHATSAPP_SOURCE,
                status=ContactStatus.OPEN.value,
                owner=UNASSIGNED_OWNER,
                notes=_AUTO_CREATED_NOTE,
                # A first message says nothing about what the customer wants, so
                # the lead joins the tenant-wide rotation. Once the chatbot can
                # classify the enquiry it will pass product lines instead and
                # the same call routes to that product's specialists.
                auto_assign=True,
            ),
        )
    except BusinessLogicException as exc:
        if exc.error_code == ErrorCode.RESOURCE_ALREADY_EXISTS:
            # A retried delivery of the same first message won the race; the
            # lead it created is the one this thread belongs to.
            return await find_lead_id(tenant_id, digits)
        logger.error(
            "whatsapp.lead_link.create_rejected tenant=%s phone=%s: %s",
            tenant_id,
            digits,
            exc.message,
            exc_info=True,
        )
        return None
    except Exception:
        logger.exception(
            "whatsapp.lead_link.create_failed tenant=%s phone=%s", tenant_id, digits
        )
        return None

    logger.info(
        "whatsapp.lead_link.created tenant=%s lead_id=%s phone=%s",
        tenant_id,
        contact.id,
        digits,
    )
    return contact.id

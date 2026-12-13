"""Footer newsletter signups.

Raw psycopg like ``services/users`` and ``submission_service``: the ORM class in
``libs/contracts/models/newsletter.py`` exists so Alembic can see the table, not
as a query layer.

Design notes:

* The public route is write-only. Nothing reads a subscriber back over the
  unauthenticated surface, so there is no lookup that could be used to test
  whether an address is on the list.
* A repeat signup is an update, not an error: the unique index on ``email``
  makes ``ON CONFLICT`` refresh the ticked interests and bump ``updated_at``,
  while a genuinely new address inserts.
* The honeypot is decided server-side. A filled trap still stores the row, with
  ``honeypot_filled`` set, so a wrong threshold is recoverable; the request is
  acknowledged either way because a bot must not learn it was caught.
"""

import hashlib
import hmac
import re
from typing import Any, Dict, List, Optional

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import ErrorCode, ValidationException
from backend.libs.common.logging import get_logger
from backend.libs.common.utils import DataValidator
from backend.libs.contracts.models.newsletter import MAX_INTERESTS
from backend.libs.db.connection import get_db_connection
from backend.services.forms.src.domain.schemas import NewsletterSignupRequest

logger = get_logger(__name__)

# Interest slugs are the same vocabulary the enquiry form stores for
# ``leads.sector``. The value is checked against the slug pattern rather than an
# allowlist, so adding a sector to the footer is a content change and not a
# backend deploy, while a tampered request still cannot store arbitrary text.
_INTEREST_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_INTEREST_MAX_LEN = 40


def _hash_client_ip(client_ip: Optional[str]) -> Optional[str]:
    """Salted digest of the caller's address; never the raw address itself."""
    if not client_ip or not client_ip.strip():
        return None
    secret = get_config().auth.jwt_secret_key
    digest = hmac.new(
        secret.encode("utf-8"),
        client_ip.strip().encode("utf-8"),
        hashlib.sha256,
    )
    return digest.hexdigest()[:32]


def _clean_sectors(values: Any) -> List[str]:
    """Validate, de-duplicate and cap the interest slugs.

    A malformed value is dropped rather than rejected: the address is the
    signup, and losing it because one checkbox carried a stale slug would be a
    worse outcome than storing fewer interests. The cap is what stops a
    tampered request from writing an unbounded ``text[]``.
    """
    cleaned: List[str] = []
    for value in values or []:
        slug = str(value).strip().lower()
        if not slug or len(slug) > _INTEREST_MAX_LEN:
            continue
        if not _INTEREST_RE.match(slug):
            continue
        if slug not in cleaned:
            cleaned.append(slug)
    if len(cleaned) > MAX_INTERESTS:
        raise ValidationException(
            f"At most {MAX_INTERESTS} interests per signup",
            error_code=ErrorCode.INVALID_VALUE,
            field="sectors",
        )
    return cleaned


class NewsletterService:
    """Writes footer signups into ``newsletter_subscribers``."""

    async def signup(
        self,
        payload: NewsletterSignupRequest,
        *,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Store one signup, or refresh the interests of an existing address."""
        email = (payload.email or "").strip().lower()
        email_check = DataValidator.validate_email_address(email)
        if not email_check.is_valid:
            raise ValidationException(
                "Please enter a valid email address",
                error_code=ErrorCode.INVALID_FORMAT,
                field="email",
                details={"reasons": email_check.errors},
            )

        sectors = _clean_sectors(payload.sectors)
        honeypot_filled = bool((payload.honeypot or "").strip())

        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                # ``xmax = 0`` is the standard test for "this row was inserted"
                # rather than "this row was updated by ON CONFLICT", which is
                # what tells the caller a repeat signup from a new one.
                await cur.execute(
                    """
                    INSERT INTO newsletter_subscribers (
                        email, sectors, source_page, page_url, referrer,
                        honeypot_filled, client_ip_hash, user_agent
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (email) DO UPDATE
                    SET sectors = EXCLUDED.sectors,
                        source_page = EXCLUDED.source_page,
                        page_url = EXCLUDED.page_url,
                        referrer = EXCLUDED.referrer,
                        user_agent = EXCLUDED.user_agent,
                        updated_at = now()
                    RETURNING (xmax = 0) AS inserted
                    """,
                    (
                        email,
                        sectors,
                        payload.source_page or "/",
                        payload.page_url,
                        payload.referrer,
                        honeypot_filled,
                        _hash_client_ip(client_ip),
                        (user_agent or "")[:400] or None,
                    ),
                )
                row = await cur.fetchone()
            await conn.commit()

        inserted = bool(row["inserted"]) if row else False
        logger.info(
            "Newsletter signup: %s (%s)",
            email,
            "new" if inserted else "existing address, interests refreshed",
        )
        return {"received": True, "subscribed": True, "duplicate": not inserted}


_newsletter_service: Optional[NewsletterService] = None


def get_newsletter_service() -> NewsletterService:
    """Return the process-wide newsletter service."""
    global _newsletter_service
    if _newsletter_service is None:
        _newsletter_service = NewsletterService()
    return _newsletter_service

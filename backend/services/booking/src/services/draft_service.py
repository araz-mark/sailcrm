"""Resumable wizard state.

A draft is scratch work, not a lead (decision D7): it is created at step 1, saved
on every step, and expires after a fortnight. Nothing here writes a lead — an
abandoned form must never reach the pipeline — which is why the token, not an
email address, identifies the record and why ``GET /draft`` answers 404 rather
than 403 for a token it does not know.

Two behaviours are worth knowing before editing:

* **Saving merges, it does not replace.** The body is the step the visitor just
  finished, so answers and contact fields are patched onto what is stored. A
  profession change is the exception the questionnaire enforces: normalising the
  merged answers against the new profession drops the previous section's replies,
  which is the content.md §2 rule.
* **A slot is checked, not trusted.** ``slot_start`` is compared against the live
  diary before it is stored, so a visitor who leaves a tab open overnight learns
  on the next save rather than at confirm.

The token is returned exactly once, on create, and only its SHA-256 digest is
stored: a database leak cannot be replayed against the API.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb

from backend.libs.common.exceptions import BusinessLogicException, ErrorCode, ValidationException
from backend.libs.common.logging import get_logger
from backend.libs.common.utils import normalise_email, normalise_phone
from backend.libs.db.connection import get_db_connection
from backend.services.booking.src.domain import questionnaire, refs
from backend.services.booking.src.domain.schemas import (
    MAX_TRACKING_URL,
    ContactPayload,
    DraftSaveRequest,
)
from backend.services.booking.src.services.availability_service import (
    AvailabilityService,
    get_availability_service,
)

logger = get_logger(__name__)

# How long a half-finished wizard is kept. Long enough to survive "I will come
# back to this tonight", short enough that the table stays small.
DRAFT_TTL_DAYS = 14

# 32 random bytes, url-safe base64. Only the digest is stored.
TOKEN_BYTES = 32

# The quote page hands a reference back in the URL; it is a slug, never free text.
_GREY_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,59}$")

# Every column a caller may read back. ``token_hash`` is deliberately absent.
DRAFT_COLUMNS = """
    id, status, profession, meeting_method, slot_start, invitee_timezone,
    first_name, last_name, email, telephone, telephone_raw, answers,
    quote_reference, source_page, page_url, referrer, lead_id, expires_at,
    created_at, updated_at
"""


def hash_token(token: str) -> str:
    """SHA-256 of the token. The only form of it that is ever stored."""
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def new_token() -> str:
    """A fresh opaque draft token (returned to the browser once)."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def draft_state(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Map a ``booking_drafts`` row to the resumable shape ``GET /draft`` serves."""
    return {
        "status": row["status"],
        "profession": row["profession"],
        "method": row["meeting_method"],
        "slot_start": row["slot_start"],
        "invitee_timezone": row["invitee_timezone"],
        "contact": {
            "first_name": row["first_name"],
            "last_name": row["last_name"],
            "email": row["email"],
            "telephone": row["telephone_raw"] or row["telephone"],
        },
        "answers": row["answers"] or {},
        "quote_reference": row["quote_reference"],
        "source_page": row["source_page"],
        "expires_at": row["expires_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _not_found() -> BusinessLogicException:
    return BusinessLogicException(
        "That booking session has ended. Please start again.",
        error_code=ErrorCode.DRAFT_NOT_FOUND,
        http_status=404,
    )


def _expired() -> BusinessLogicException:
    return BusinessLogicException(
        "That booking session has expired. Please start again.",
        error_code=ErrorCode.DRAFT_EXPIRED,
        http_status=400,
    )


def _slot_taken() -> BusinessLogicException:
    return BusinessLogicException(
        "That time was just taken. Please choose another.",
        error_code=ErrorCode.SLOT_UNAVAILABLE,
        http_status=409,
    )


class DraftService:
    """Create, patch and read back the wizard's draft."""

    def __init__(self, availability: Optional[AvailabilityService] = None) -> None:
        self._availability = availability

    def _diary(self) -> AvailabilityService:
        return self._availability or get_availability_service()

    # --------------------------------------------------------------- reading --

    async def get(self, token: str) -> Dict[str, Any]:
        """The whole resumable state, or 404 for an unknown/expired token."""
        if not (token or "").strip():
            raise _not_found()
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {DRAFT_COLUMNS} FROM booking_drafts WHERE token_hash = %s",
                    (hash_token(token.strip()),),
                )
                row = await cur.fetchone()

        if row is None:
            raise _not_found()
        if row["status"] == "expired" or row["expires_at"] <= datetime.now(timezone.utc):
            raise _expired()
        return draft_state(row)

    # --------------------------------------------------------------- writing --

    async def save(self, payload: DraftSaveRequest) -> Dict[str, Any]:
        """Create a draft (no token) or patch one (token)."""
        token = (payload.token or "").strip()
        if token:
            return await self._update(token, payload)
        return await self._create(payload)

    async def _create(self, payload: DraftSaveRequest) -> Dict[str, Any]:
        # Step 1 answers "who are you?", so a draft without it has nothing to
        # resume; the wizard always sends it, and a bare POST should not litter
        # the table.
        profile = refs.profession(payload.profession)
        method = refs.meeting_method(payload.method) if payload.method else None
        if payload.slot_start is not None:
            await self._assert_free(payload.slot_start)

        contact = self._contact(payload.contact)
        answers = questionnaire.normalise(profile.id, payload.answers or {}, strict=False)

        token = new_token()
        expires_at = datetime.now(timezone.utc) + timedelta(days=DRAFT_TTL_DAYS)
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO booking_drafts
                        (token_hash, status, profession, meeting_method, slot_start,
                         invitee_timezone, first_name, last_name, email, telephone,
                         telephone_raw, answers, quote_reference, source_page,
                         page_url, referrer, expires_at)
                    VALUES (%s, 'draft', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s)
                    RETURNING id, status, created_at, updated_at, expires_at
                    """,
                    (
                        hash_token(token),
                        profile.id,
                        method,
                        payload.slot_start,
                        refs.timezone(),
                        contact["first_name"],
                        contact["last_name"],
                        contact["email"],
                        contact["telephone"],
                        contact["telephone_raw"],
                        Jsonb(answers),
                        self._quote_reference(payload.quote_reference),
                        self._source_page(payload.source_page),
                        self._tracking_url(payload.page_url),
                        self._tracking_url(payload.referrer),
                        expires_at,
                    ),
                )
                row = await cur.fetchone()
            await conn.commit()

        logger.info("booking.draft_created: id=%s profession=%s", row["id"], profile.id)
        return {
            # Returned once; only the digest is stored.
            "token": token,
            "status": row["status"],
            "expires_at": row["expires_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    async def _update(self, token: str, payload: DraftSaveRequest) -> Dict[str, Any]:
        sent = payload.model_fields_set
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {DRAFT_COLUMNS} FROM booking_drafts WHERE token_hash = %s FOR UPDATE",
                    (hash_token(token),),
                )
                row = await cur.fetchone()
                if row is None:
                    raise _not_found()
                if row["expires_at"] <= datetime.now(timezone.utc):
                    raise _expired()
                if row["status"] == "booked":
                    raise BusinessLogicException(
                        "This call is already booked.",
                        error_code=ErrorCode.BOOKING_ALREADY_CONFIRMED,
                        http_status=409,
                    )
                if row["status"] == "confirming":
                    raise BusinessLogicException(
                        "We are confirming this booking. Please wait a moment.",
                        error_code=ErrorCode.BOOKING_IN_PROGRESS,
                        http_status=409,
                    )

                values: List[Any] = []
                assignments: List[str] = []

                profession_id = row["profession"]
                if "profession" in sent and payload.profession:
                    profession_id = refs.profession(payload.profession).id
                    assignments.append("profession = %s")
                    values.append(profession_id)

                if "method" in sent and payload.method:
                    assignments.append("meeting_method = %s")
                    values.append(refs.meeting_method(payload.method))

                if "slot_start" in sent and payload.slot_start is not None:
                    await self._assert_free(payload.slot_start)
                    assignments.append("slot_start = %s")
                    values.append(payload.slot_start)

                if "contact" in sent and payload.contact is not None:
                    contact = self._contact(payload.contact)
                    for column in ("first_name", "last_name", "email", "telephone", "telephone_raw"):
                        if contact[column] is None:
                            continue
                        assignments.append(f"{column} = %s")
                        values.append(contact[column])

                if "answers" in sent:
                    merged: Dict[str, Any] = dict(row["answers"] or {})
                    merged.update(payload.answers or {})
                    # Lenient: an autosave must never fail because a widget sent
                    # an option that was hidden by another answer.
                    cleaned = questionnaire.normalise(profession_id, merged, strict=False)
                    assignments.append("answers = %s")
                    values.append(Jsonb(cleaned))

                if "quote_reference" in sent:
                    assignments.append("quote_reference = %s")
                    values.append(self._quote_reference(payload.quote_reference))

                if "source_page" in sent:
                    assignments.append("source_page = %s")
                    values.append(self._source_page(payload.source_page))

                if "page_url" in sent:
                    assignments.append("page_url = %s")
                    values.append(self._tracking_url(payload.page_url))

                if "referrer" in sent:
                    assignments.append("referrer = %s")
                    values.append(self._tracking_url(payload.referrer))

                if not assignments:
                    return {
                        "status": row["status"],
                        "expires_at": row["expires_at"],
                        "created_at": row["created_at"],
                        "updated_at": row["updated_at"],
                    }

                assignments.append("updated_at = now()")
                values.append(hash_token(token))
                await cur.execute(
                    f"""
                    UPDATE booking_drafts SET {", ".join(assignments)}
                    WHERE token_hash = %s
                    RETURNING status, expires_at, created_at, updated_at
                    """,
                    values,
                )
                updated = await cur.fetchone()
            await conn.commit()

        return {
            "status": updated["status"],
            "expires_at": updated["expires_at"],
            "created_at": updated["created_at"],
            "updated_at": updated["updated_at"],
        }

    # -------------------------------------------------------------- helpers --

    async def _assert_free(self, slot_start: datetime) -> None:
        if not await self._diary().is_free(slot_start):
            raise _slot_taken()

    @staticmethod
    def _contact(contact: Optional[ContactPayload]) -> Dict[str, Any]:
        """Normalise the contact block; a bad email is rejected, a bad phone is kept."""
        if contact is None:
            return {
                "first_name": None,
                "last_name": None,
                "email": None,
                "telephone": None,
                "telephone_raw": None,
            }

        email_raw = (contact.email or "").strip()
        email = normalise_email(email_raw) if email_raw else None
        if email_raw and email is None:
            raise ValidationException(
                "Enter an email address we can reach you at",
                error_code=ErrorCode.INVALID_FORMAT,
                field="contact.email",
            )

        phone_raw = (contact.telephone or "").strip() or None
        return {
            "first_name": (contact.first_name or "").strip() or None,
            "last_name": (contact.last_name or "").strip() or None,
            "email": email,
            # A typo'd number is still worth keeping: intake stores the raw text
            # and leaves the E.164 column empty (see libs/common/utils).
            "telephone": normalise_phone(phone_raw),
            "telephone_raw": phone_raw,
        }

    @staticmethod
    def _quote_reference(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        candidate = value.strip()
        if not candidate:
            return None
        if not _GREY_SLUG_RE.match(candidate):
            raise ValidationException(
                "That quote reference is not one we issued",
                error_code=ErrorCode.INVALID_FORMAT,
                field="quote_reference",
            )
        return candidate

    @staticmethod
    def _source_page(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        candidate = value.strip()
        if not candidate:
            return None
        if not candidate.startswith("/"):
            candidate = f"/{candidate}"
        return candidate[:255]

    @staticmethod
    def _tracking_url(value: Optional[str]) -> Optional[str]:
        """Keep an absolute http(s) URL; drop anything else.

        ``document.referrer`` can be empty, ``about:blank`` or an app scheme,
        and the page URL is written by the browser. None of that is worth
        failing a save over, so whatever we cannot trust is stored as NULL.
        """
        candidate = (value or "").strip()
        if not candidate:
            return None
        parsed = urlsplit(candidate)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return None
        return candidate[:MAX_TRACKING_URL]


_service: Optional[DraftService] = None


def get_draft_service() -> DraftService:
    """Process-wide instance; it holds no state, but callers share the diary."""
    global _service
    if _service is None:
        _service = DraftService()
    return _service


__all__ = [
    "DRAFT_COLUMNS",
    "DRAFT_TTL_DAYS",
    "DraftService",
    "draft_state",
    "get_draft_service",
    "hash_token",
    "new_token",
]

"""Request shapes for the public booking endpoints.

Only the *shape* is enforced here (types, lengths, how many bytes we are willing
to read). The rules that need the questionnaire, the calendar or the config —
is this a real profession, is this slot still free, is this answer one we offer —
live in the services, so they can answer with the platform envelope naming the
field instead of a bare 422.

``slot_start`` arrives from the browser as ``2026-12-15T14:30:00Z``. It is
normalised to an aware UTC datetime on the way in: every instant this service
compares, stores or sends to Calendly is UTC, and a naive datetime would be
silently interpreted as local time by the database.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Mirrors the storage caps in the models, so a body is rejected before it can
# reach a column that would truncate or fail.
MAX_NAME = 100
MAX_EMAIL = 255
MAX_PHONE = 40
MAX_SOURCE_PAGE = 255
MAX_QUOTE_REFERENCE = 60
# A page URL or referrer, matching the 2 KB the enquiry form already accepts.
MAX_TRACKING_URL = 2000

# A booking token is 32 random bytes, url-safe base64. The bound is generous so
# a future format change does not need a coordinated deploy.
MAX_TOKEN = 128

# A reCAPTCHA v3 token is ~1.5 KB today; 4 KB leaves headroom without letting a
# request body grow unbounded.
MAX_RECAPTCHA_TOKEN = 4096


class ContactPayload(BaseModel):
    """Who is coming to the call. Every field is optional per field, but the
    service requires the ones that make a booking contactable."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    first_name: Optional[str] = Field(None, max_length=MAX_NAME)
    last_name: Optional[str] = Field(None, max_length=MAX_NAME)
    email: Optional[str] = Field(None, max_length=MAX_EMAIL)
    telephone: Optional[str] = Field(None, max_length=MAX_PHONE)


class DraftSaveRequest(BaseModel):
    """Create or patch a draft.

    One endpoint, two behaviours: no ``token`` creates a draft and returns one;
    a ``token`` patches the fields that were sent (``None`` means "leave it
    alone", which is why every field is optional). The wizard saves on each
    step, so a partial body is the normal case.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    token: Optional[str] = Field(None, max_length=MAX_TOKEN)
    profession: Optional[str] = Field(None, max_length=60)
    method: Optional[str] = Field(None, max_length=20)
    slot_start: Optional[datetime] = None
    contact: Optional[ContactPayload] = None
    answers: Optional[Dict[str, Any]] = Field(default_factory=dict)
    quote_reference: Optional[str] = Field(None, max_length=MAX_QUOTE_REFERENCE)
    source_page: Optional[str] = Field(None, max_length=MAX_SOURCE_PAGE)
    # The page the wizard was opened on and how the visitor got there. Both are
    # best-effort attribution, so an unusable value is dropped rather than
    # rejected — the visitor's booking outranks our tracking.
    page_url: Optional[str] = Field(None, max_length=MAX_TRACKING_URL)
    referrer: Optional[str] = Field(None, max_length=MAX_TRACKING_URL)

    @field_validator("slot_start")
    @classmethod
    def _utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is None:
            return None
        if value.tzinfo is None:
            # A browser may omit the offset; a slot without one can only mean
            # UTC, because that is what /availability answers with.
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class ConfirmRequest(BaseModel):
    """Book the meeting for a stored draft.

    The answers are deliberately absent: they are read from the draft, so a
    client cannot swap them between save and confirm. The token may also travel
    in the ``X-Booking-Draft`` header, which is how ``GET /draft`` reads it.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    token: Optional[str] = Field(None, max_length=MAX_TOKEN)
    skip_questions: bool = False
    idempotency_key: Optional[str] = Field(None, max_length=64)
    recaptcha_token: Optional[str] = Field(None, max_length=MAX_RECAPTCHA_TOKEN)
    # The fine print acceptance. Required in production; the wizard ticks it by
    # pressing the final button, so a `false` here means the body was synthesised.
    consent: bool = False


__all__ = [
    "ConfirmRequest",
    "ContactPayload",
    "DraftSaveRequest",
]

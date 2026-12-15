"""Inbound website form submissions.

Every form on the marketing site posts JSON to ``POST /api/v1/public/leads``.
That body is written here before anything else looks at it: the row is the
evidence of what the browser actually sent. Nothing inserts a second copy and
nothing deletes a row; staff may only correct the normalised projection (a
mistyped email, a reclassified sector), never ``payload``. The mutable,
staff-facing view of the same enquiry lives in ``leads`` (exactly one row per
submission).

Columns are deliberately narrow: the fields staff filter and search on are
real columns with indexes, and anything the markup grows beyond that lands in
``extra``. ``payload`` keeps the untouched request body so a later schema
change can backfill from history instead of asking the enquirer again.

The table has no ``updated_at``: rows are never updated, so the column would
only ever repeat ``created_at``.
"""

import uuid
from typing import Any, Dict, Mapping

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

from backend.libs.contracts.models.base import Base

# The forms the site actually ships. A new form key is a deliberate change on
# both sides: the dashboard filters on this value, so arbitrary strings from
# the internet are rejected rather than stored and never seen again.
#
# ``booking_request`` is written by the booking service, not by the browser: a
# confirmed Calendly appointment needs a submission row so its lead satisfies the
# ``leads.submission_id`` NOT NULL UNIQUE invariant, and that row carries the
# draft snapshot as evidence exactly like an enquiry does.
# ``calendly_meeting`` is written by the Calendly sync when a meeting was booked
# directly in Calendly and has no website draft behind it.
FORM_KEYS = frozenset(
    {
        "free_consultation",
        "enquiry_card",
        "contact_enquiry",
        "booking_request",
        "calendly_meeting",
    }
)

# The services pill group is capped so a single request cannot write an
# unbounded ``text[]``.
MAX_SERVICES = 12

# List projection: what a results page needs, joined to its lead row.
# ``payload`` is never part of it — the verbatim body is only read when
# backfilling. ``telephone_raw`` rides along because the normalised E.164 is
# empty for any number we could not parse, and a table that shows a dash for a
# number the visitor did type is worse than one showing their own text.
# ``spam_signals`` is the machine reason a row was filed under spam, so the
# list can badge it without reading the payload.
SUBMISSION_LIST_COLUMNS = """
    fs.id, fs.form_key, fs.source_page, fs.first_name, fs.last_name,
    fs.email, fs.telephone, fs.telephone_raw, fs.practice_name, fs.services,
    fs.honeypot_filled, fs.spam_signals, fs.created_at,
    l.id AS lead_id, l.stage AS lead_stage, l.owner AS lead_owner,
    l.priority AS lead_priority, l.source AS lead_source,
    l.followup_date AS lead_followup_date
"""

# Detail-only columns: a page of results stays small, one record shows
# everything the enquirer typed plus the machine context, and the lead fields
# staff filled in after intake.
SUBMISSION_DETAIL_EXTRA = """
    fs.page_url, fs.referrer, fs.sector, fs.message,
    fs.extra, fs.payload, fs.submitted_in_ms, fs.user_agent,
    fs.client_ip_hash, fs.client_city, fs.client_region,
    fs.client_country_code, fs.client_geo_source, fs.idempotency_key,
    fs.recaptcha_score, fs.recaptcha_verified, fs.recaptcha_reason,
    fs.recaptcha_hostname, l.updated_at AS lead_updated_at,
    l.followers AS lead_followers,
    l.business_name AS lead_business_name, l.street_address AS lead_street_address,
    l.city AS lead_city, l.postal_code AS lead_postal_code, l.website AS lead_website,
    l.role AS lead_role, l.tags AS lead_tags, l.open_status AS lead_open_status,
    l.closed_at AS lead_closed_at, l.won_at AS lead_won_at,
    l.cold_lead_at AS lead_cold_lead_at
"""

SUBMISSION_DETAIL_COLUMNS = f"{SUBMISSION_LIST_COLUMNS}, {SUBMISSION_DETAIL_EXTRA}"


def serialize_submission(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Map a submission row (joined to its lead) to the API shape.

    Only the columns listed above are read; ``row`` is a psycopg ``dict_row``,
    so detail fields are simply absent from list queries.
    """
    data: Dict[str, Any] = {
        "id": str(row["id"]),
        "form_key": row["form_key"],
        "source_page": row["source_page"],
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "email": row["email"],
        "telephone": row["telephone"],
        "telephone_raw": row["telephone_raw"],
        "practice_name": row["practice_name"],
        "services": list(row["services"] or []),
        "honeypot_filled": row["honeypot_filled"],
        "spam_signals": list(row.get("spam_signals") or []),
        "created_at": row["created_at"],
        "lead": {
            "id": str(row["lead_id"]) if row.get("lead_id") else None,
            "stage": row.get("lead_stage"),
            "owner": str(row["lead_owner"]) if row.get("lead_owner") else None,
            "priority": row.get("lead_priority"),
            "source": row.get("lead_source"),
            "followup_date": row.get("lead_followup_date"),
        },
    }

    if "payload" in row:
        data.update(
            {
                "page_url": row["page_url"],
                "referrer": row["referrer"],
                "sector": row["sector"],
                "message": row["message"],
                "extra": row["extra"],
                "payload": row["payload"],
                "submitted_in_ms": row["submitted_in_ms"],
                "user_agent": row["user_agent"],
                "client_ip_hash": row["client_ip_hash"],
                "client_city": row.get("client_city"),
                "client_region": row.get("client_region"),
                "client_country_code": row.get("client_country_code"),
                "client_geo_source": row.get("client_geo_source"),
                "idempotency_key": row["idempotency_key"],
                "recaptcha_score": row.get("recaptcha_score"),
                "recaptcha_verified": row.get("recaptcha_verified"),
                "recaptcha_reason": row.get("recaptcha_reason"),
                "recaptcha_hostname": row.get("recaptcha_hostname"),
            }
        )
        data["lead"].update(
            {
                "updated_at": row.get("lead_updated_at"),
                "business_name": row.get("lead_business_name"),
                "street_address": row.get("lead_street_address"),
                "city": row.get("lead_city"),
                "postal_code": row.get("lead_postal_code"),
                "website": row.get("lead_website"),
                "role": row.get("lead_role"),
                "tags": list(row.get("lead_tags") or []),
                "followers": [str(item) for item in (row.get("lead_followers") or [])],
                "open_status": row.get("lead_open_status"),
                "closed_at": row.get("lead_closed_at"),
                "won_at": row.get("lead_won_at"),
                "cold_lead_at": row.get("lead_cold_lead_at"),
            }
        )

    return data


class FormSubmission(Base):
    """One posted form body, exactly as received."""

    __tablename__ = "form_submissions"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # Which form on the page (see FORM_KEYS). Stored as text rather than an
    # enum: adding a form is a content change, not a schema migration.
    form_key = Column(String(40), nullable=False)
    # Server-rendered attribution — the page template writes this in, so it is
    # correct even when the visitor arrives via a redirect or a canonical URL.
    source_page = Column(String(255), nullable=False)
    page_url = Column(Text, nullable=True)
    referrer = Column(Text, nullable=True)

    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    email = Column(String(255), nullable=False)
    # E.164 for dialling and de-duplication; the raw input is kept beside it
    # because users type spacing, brackets and country prefixes in every form.
    telephone = Column(String(32), nullable=True)
    telephone_raw = Column(String(40), nullable=True)

    # Optional by product decision: the four-field consultation card has no
    # practice, and the enquiry card does not require one either.
    practice_name = Column(String(150), nullable=True)
    sector = Column(String(40), nullable=True)
    message = Column(Text, nullable=True)
    services = Column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))

    # Fields the markup grew that the API does not model, plus the verbatim
    # request body.
    extra = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    payload = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    # Bot signals. The honeypot and the fill timer are decided server-side and
    # never trusted from the client; ``spam_signals`` records which of them (or
    # which reCAPTCHA verdict) filed this row under the spam stage.
    honeypot_filled = Column(Boolean, nullable=False, server_default=text("false"))
    submitted_in_ms = Column(Integer, nullable=True)
    spam_signals = Column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )

    # reCAPTCHA v3 evidence, written once at intake and never rewritten: the
    # score is what makes a spam decision explainable months later. NULL means
    # Google was never asked (no token, no secret, verifier unreachable) and the
    # row is *unscored*, which must never read as a score of zero.
    recaptcha_score = Column(Float, nullable=True)
    recaptcha_verified = Column(Boolean, nullable=True)
    recaptcha_reason = Column(String(60), nullable=True)
    # The host Google says the token was solved on; a mismatch with our own
    # domains is worth seeing before a lead is deleted.
    recaptcha_hostname = Column(String(255), nullable=True)

    # Never the raw address: only a salted hash, enough to spot a burst from
    # one source without keeping personal data we do not need.
    client_ip_hash = Column(String(64), nullable=True)
    # City-level visitor location, resolved once at intake from the address
    # above (Cloudflare's headers when proxied, an HTTPS lookup otherwise). NULL
    # means "not resolved": a private address, a throttled provider, a stripped
    # header or GEOIP_ENABLED=false. Enrichment, never a precondition.
    client_city = Column(String(120), nullable=True)
    client_region = Column(String(120), nullable=True)
    client_country_code = Column(String(2), nullable=True)
    # Which source answered — "cloudflare" or "lookup" — so a stored NULL is
    # explainable months later.
    client_geo_source = Column(String(20), nullable=True)
    user_agent = Column(String(400), nullable=True)

    # Generated once per submit by the browser; the unique constraint is what
    # makes a retried POST (double click, flaky network, proxy replay) a no-op
    # instead of a second lead.
    idempotency_key = Column(String(64), nullable=False)

    # Filled by Postgres; every write is raw SQL from the service.
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )

    __table_args__ = (
        # A retried POST must not become a second lead.
        UniqueConstraint("idempotency_key", name="uq_form_submissions_idempotency_key"),
        # Every index ends in (created_at, id) so the default newest-first
        # paging is served by a backwards index scan; declared ascending to
        # keep autogenerate quiet. Same convention as ``users``.
        Index("ix_form_submissions_created_at_id", "created_at", "id"),
        Index("ix_form_submissions_form_key_created_at", "form_key", "created_at", "id"),
        Index("ix_form_submissions_source_page_created_at", "source_page", "created_at", "id"),
        Index("ix_form_submissions_telephone", "telephone"),
        # The dashboard search sends ``ILIKE '%term%'`` over these, which no
        # b-tree can serve.
        Index(
            "ix_form_submissions_email_trgm",
            "email",
            postgresql_using="gin",
            postgresql_ops={"email": "gin_trgm_ops"},
        ),
        Index(
            "ix_form_submissions_first_name_trgm",
            "first_name",
            postgresql_using="gin",
            postgresql_ops={"first_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_form_submissions_last_name_trgm",
            "last_name",
            postgresql_using="gin",
            postgresql_ops={"last_name": "gin_trgm_ops"},
        ),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<FormSubmission {self.form_key} {self.source_page} {self.email}>"

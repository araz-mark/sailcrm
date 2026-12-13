"""Public intake contract.

The request DTO lives in ``domain`` rather than ``api`` because the service
takes it as an argument: ``api`` depends on ``domain`` and ``services``, never
the other way round.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.libs.contracts.models.form_submission import MAX_SERVICES
from backend.libs.contracts.models.newsletter import MAX_INTERESTS


class LeadLanding(BaseModel):
    """The session's landing record, as ``assets/js/track.js`` stores it.

    The marketing site is multi-page: the click id and UTMs that brought the
    visitor here are gone from the address bar by the page that carries the
    form. The script keeps this record in ``sessionStorage`` and posts it with
    the enquiry so intake can build the same touch the collector would have.

    Only sent when analytics consent was granted; the fields mirror
    ``TrackingLanding`` because both feed the same classifier.
    """

    model_config = ConfigDict(extra="ignore")

    url: Optional[str] = Field(None, max_length=2048)
    ref: Optional[str] = Field(None, max_length=2048)
    ts: Optional[int] = None

    gclid: Optional[str] = Field(None, max_length=2048)
    gbraid: Optional[str] = Field(None, max_length=2048)
    wbraid: Optional[str] = Field(None, max_length=2048)
    gad_source: Optional[str] = Field(None, max_length=80)
    fbclid: Optional[str] = Field(None, max_length=2048)

    utm_source: Optional[str] = Field(None, max_length=255)
    utm_medium: Optional[str] = Field(None, max_length=255)
    utm_campaign: Optional[str] = Field(None, max_length=500)
    utm_id: Optional[str] = Field(None, max_length=255)
    utm_term: Optional[str] = Field(None, max_length=255)
    utm_content: Optional[str] = Field(None, max_length=255)


class LeadIntakeRequest(BaseModel):
    """One posted form, in the shape ``assets/js/forms.js`` sends it.

    Email and telephone are plain strings on purpose: the service validates
    them and raises the platform's ``{error, error_code, details}`` envelope,
    which the site script already displays. Letting Pydantic reject them would
    return FastAPI's 422 ``detail`` list, which the script cannot render.
    """

    # ``extra="ignore"``: the script forwards any field the markup grows, and
    # dropping what this model does not name is safer than a 422.
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    form_key: str = Field(
        ..., max_length=40, description="free_consultation | enquiry_card | contact_enquiry"
    )
    source_page: str = Field(
        ..., max_length=255, description="Server-rendered page path, e.g. /services/gp-partners/"
    )
    page_url: Optional[str] = Field(None, max_length=2000)
    referrer: Optional[str] = Field(None, max_length=2000)

    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., min_length=3, max_length=255)
    # Optional like the markup: every shipped form labels the phone number
    # without a required asterisk. The service stores whatever was typed in
    # ``telephone_raw`` and leaves the E.164 column empty when it cannot parse.
    telephone: Optional[str] = Field(None, max_length=40)

    # Optional on both site forms by product decision.
    practice_name: Optional[str] = Field(None, max_length=150)
    sector: Optional[str] = Field(None, max_length=40)
    message: Optional[str] = Field(None, max_length=5000)
    services: List[str] = Field(default_factory=list, max_length=MAX_SERVICES)

    # Anything the markup added that this model does not name.
    extra: Dict[str, Any] = Field(default_factory=dict)

    # Anti-spam signals. The honeypot is a hidden "company" input a person
    # never sees; ``submitted_in_ms`` is how long the visitor spent on the form.
    honeypot: Optional[str] = Field(None, max_length=200)
    submitted_in_ms: Optional[int] = Field(None, ge=0)
    submitted_at: Optional[datetime] = Field(
        None, description="Client clock; informational only"
    )

    # reCAPTCHA v3 token minted by ``assets/js/forms.js`` at submit time. It is
    # verified once, here, by ``libs/security/recaptcha.assess``; the score is
    # what files a submission under the spam stage. Absent when the script was
    # blocked, in which case the submission is stored unscored rather than
    # refused. Never stored: the raw token is single-use and has no forensic
    # value once Google has answered.
    recaptcha_token: Optional[str] = Field(None, max_length=4096)

    # Generated per submit by the browser, so a retried POST is a no-op.
    idempotency_key: str = Field(..., min_length=8, max_length=64)

    # First-party tracking ids from ``assets/js/track.js``. All three are
    # absent unless analytics consent was granted: the collector mints them
    # after the decision and the form never invents them. A client-sent id is
    # matched against the session's owner before anything is linked.
    visitor_id: Optional[UUID] = None
    session_id: Optional[UUID] = None
    page_view_id: Optional[UUID] = None
    # The landing record for the session (see ``LeadLanding``).
    landing: Optional[LeadLanding] = None


class NewsletterSignupRequest(BaseModel):
    """One footer newsletter signup.

    Only the address is required: the interest checkboxes are optional because
    a visitor who just wants the monthly update should not be forced to pick a
    sector. ``sectors`` carries the same slugs the enquiry form stores, and the
    three anti-spam signals mirror ``LeadIntakeRequest`` so the public route
    needs no second policy.

    Email stays a plain string for the same reason as intake: the service
    raises the platform's ``{error, error_code, details}`` envelope, which the
    footer script renders inline, instead of Pydantic's unrenderable 422.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    email: str = Field(..., min_length=3, max_length=255)
    sectors: List[str] = Field(default_factory=list, max_length=MAX_INTERESTS)
    source_page: str = Field(
        ..., max_length=255, description="Server-rendered page path, e.g. /insights/"
    )
    page_url: Optional[str] = Field(None, max_length=2000)
    referrer: Optional[str] = Field(None, max_length=2000)

    honeypot: Optional[str] = Field(None, max_length=200)
    submitted_in_ms: Optional[int] = Field(None, ge=0)

    visitor_id: Optional[UUID] = None
    session_id: Optional[UUID] = None
    page_view_id: Optional[UUID] = None

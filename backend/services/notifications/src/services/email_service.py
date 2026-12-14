"""Internal staff emails for new leads and new online bookings.

The CRM bell (``notification_service``) already tells admins and editors about
new work while they have the dashboard open; this module adds the email copy of
the same event, rendered from one shared HTML template with the Sial logo so
the two channels never drift apart.

Design notes:

* **Same recipients, same moment.** The caller resolves the active admins and
  editors once and passes them in; every recipient gets a personalised greeting
  (``Dear {name},``) over a single SMTP connection.
* **Booking emails omit the questionnaire.** Staff read the meeting details
  (when, method, reference, status) and the contact card, exactly as the CRM's
  Meeting section shows them — the visitor's answers stay in the CRM.
* **Labels mirror the CRM catalogues.** Sector, service, profession, meeting
  method and status slugs are stored raw; they are translated here with the
  same maps the dashboard uses (``frontend/src/features/leads/catalog.ts`` and
  ``bookings/catalog.ts``) and fall back to the raw slug for anything new.
* **Best effort.** Every helper swallows its own errors so an SMTP outage can
  never fail intake or a booking.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape

from backend.libs.common.config import EmailConfig, get_config
from backend.libs.integrations.email import OutgoingEmail, send_emails

logger = logging.getLogger(__name__)

_TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "templates" / "email"

_template_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
    trim_blocks=True,
    lstrip_blocks=True,
)

_DASH = "—"

_LOGO_ALT = "SIAL Accountants"
_FOOTER_NOTE = (
    "This is an automated notification from the Sial Accountants CRM. "
    "Please do not reply to this email."
)
_FOOTER_SIGNATURE = "Sial Accountants · CRM notifications"
_FOOTER_ADDRESS = (
    "Sial Chartered Certified Accountants · 8 Station Parade, High Street, "
    "Wanstead, London E11 1QF"
)

try:  # Every public time on the site and in the CRM is quoted in UK time.
    _DISPLAY_ZONE = ZoneInfo("Europe/London")
except Exception:  # pragma: no cover - a container without tzdata still serves
    _DISPLAY_ZONE = timezone.utc

# Option labels from frontend/src/features/leads/catalog.ts. A slug added to
# the site renders as itself until it is listed here.
_SECTOR_LABELS: Dict[str, str] = {
    "medical-gp": "Medical / GP",
    "medical-consultant": "Medical / Consultant",
    "medical-registrar": "Medical / Registrar",
    "medical-locum": "Medical / Locum",
    "opticians": "Opticians",
    "dental": "Dental",
    "pharmacists": "Pharmacists",
    "small-business": "Small business",
    "property-business": "Property business",
    "other": "Other",
    "sme": "SME",
}

_SERVICE_LABELS: Dict[str, str] = {
    "60-day-capital-gains-tax-return": "60-day Capital Gains Tax return",
    "accounts-and-bookkeeping": "Accounts and bookkeeping",
    "allowable-expenses": "Allowable expenses",
    "annual-accounts": "Annual accounts",
    "annual-allowance-and-scheme-pays": "Annual allowance and Scheme Pays",
    "bookkeeping-and-payroll": "Bookkeeping and payroll",
    "bookkeeping-and-vat": "Bookkeeping and VAT",
    "buying-a-practice": "Buying a practice",
    "buying-or-selling-a-pharmacy": "Buying or selling a pharmacy",
    "buying-or-selling-a-practice": "Buying or selling a practice",
    "capital-gains-tax": "Capital gains tax",
    "choosing-a-business-structure": "Choosing a business structure",
    "commercial-property": "Commercial property",
    "construction-and-cis": "Construction and CIS",
    "expenses-and-deductions": "Expenses and deductions",
    "expenses-and-mileage": "Expenses and mileage",
    "gp-partner-tax": "GP partner tax",
    "gp-practice-accounts": "GP practice accounts",
    "hmrc-enquiry": "HMRC enquiry",
    "incorporation-advice": "Incorporation advice",
    "ir35-advice": "IR35 advice",
    "ir35-review": "IR35 review",
    "limited-company-set-up": "Limited company set-up",
    "locum-gp-accounts": "Locum GP accounts",
    "locum-income": "Locum income",
    "locum-optometrist-tax-return": "Locum optometrist tax return",
    "locum-pharmacist-tax-return": "Locum pharmacist tax return",
    "locum-self-assessment": "Locum Self Assessment",
    "management-accounts-and-forecasting": "Management accounts and forecasting",
    "new-enquiry": "New enquiry",
    "nhs-pension": "NHS pension",
    "nhs-pension-and-annual-allowance": "NHS pension and annual allowance",
    "nhs-pensions": "NHS pensions",
    "opening-a-new-practice": "Opening a new practice",
    "opening-a-practice": "Opening a practice",
    "other": "Other",
    "partnership-agreement-review": "Partnership agreement review",
    "partnership-tax-return": "Partnership tax return",
    "payroll": "Payroll",
    "payroll-and-pensions": "Payroll and pensions",
    "payslip-and-tax-code-review": "Payslip and tax code review",
    "pharmacy-accounts": "Pharmacy accounts",
    "planning-for-tax-payments": "Planning for tax payments",
    "practice-accounts": "Practice accounts",
    "private-practice-income": "Private practice income",
    "private-practice-set-up": "Private practice set-up",
    "property-development": "Property development",
    "residential-lettings": "Residential lettings",
    "retirement-planning": "Retirement planning",
    "salaried-gp-tax-return": "Salaried GP tax return",
    "self-assessment-tax-return": "Self Assessment tax return",
    "self-employed-or-limited-company": "Self-employed or limited company",
    "starting-a-business": "Starting a business",
    "student-loan-repayments": "Student loan repayments",
    "superannuation-certificates": "Superannuation certificates",
    "tax-compliance": "Tax compliance",
    "tax-planning": "Tax planning",
    "tax-rebate-or-tax-code-review": "Tax rebate or tax code review",
    "tax-returns-and-planning": "Tax returns and planning",
    "type-1-annual-superannuation-certificate": "Type 1 annual superannuation certificate",
    "type-2-pension-form": "Type 2 pension form",
    "vat": "VAT",
    "vat-and-partial-exemption": "VAT and partial exemption",
    "vat-and-private-income": "VAT and private income",
    "vat-and-stock": "VAT and stock",
    "vat-registration": "VAT registration",
}

# From frontend/src/features/bookings/catalog.ts.
_MEETING_METHOD_LABELS: Dict[str, str] = {
    "phone": "Phone call",
    "teams": "Microsoft Teams",
    "zoom": "Zoom meeting",
}

_BOOKING_STATUS_LABELS: Dict[str, str] = {
    "booked": "Booked",
    "cancelled": "Cancelled",
    "rescheduled": "Rescheduled",
    "failed": "Failed",
}

_PROFESSION_LABELS: Dict[str, str] = {
    "gp-partner": "GP Partner",
    "gp-practice": "GP Practice",
    "salaried-gp": "Salaried GP",
    "locum-gp": "Locum GP",
    "nhs-consultant": "NHS Consultant",
    "private-consultant": "Private Consultant",
    "hospital-doctor": "Hospital Doctor (SAS)",
    "hospital-locum": "Hospital Locum Doctor",
    "trainee-doctor": "Medical Registrar",
    "pcn": "Primary Care Network",
    "other-medical": "Other Medical Professional",
    "dental-practice": "Dental Practice",
    "dental-associate": "Dental Associate",
    "salaried-dentist": "Salaried Dentist",
    "locum-dentist": "Locum Dentist",
    "dental-hygienist": "Dental Hygienist",
    "dental-group": "Dental Group",
    "opticians-practice": "Opticians Practice",
    "locum-optometrist": "Locum Optometrist",
    "pharmacy": "Pharmacy",
    "locum-pharmacist": "Locum Pharmacist",
    "small-business": "Small and Growing Business",
    "property-business": "Property Business",
    "other": "Not listed",
}


# ------------------------------------------------------------- formatting ----


def _clean(value: Any) -> Optional[str]:
    """Trim one fact to display text, or ``None`` when there is nothing to show."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _value(value: Any) -> str:
    """A required row value: the text, or an em dash when the fact is empty."""
    return _clean(value) or _DASH


def _humanize_slug(slug: Optional[str]) -> Optional[str]:
    """``medics_money`` -> ``Medics Money`` for a source missing its catalogue name."""
    text = _clean(slug)
    if not text:
        return None
    words = [word for word in re.split(r"[_\-\s]+", text) if word]
    return " ".join(word.capitalize() for word in words) or text


def _display_name(facts: Mapping[str, Any]) -> str:
    person = " ".join(
        part
        for part in (
            _clean(facts.get("first_name")),
            _clean(facts.get("last_name")),
        )
        if part
    )
    return (
        person
        or _clean(facts.get("business_name"))
        or _clean(facts.get("practice_name"))
        or "New enquiry"
    )


def _phone(facts: Mapping[str, Any]) -> Optional[str]:
    """What the visitor typed when we have it, else the normalised number."""
    return _clean(facts.get("telephone_raw")) or _clean(facts.get("telephone"))


def _lead_source_name(facts: Mapping[str, Any]) -> Optional[str]:
    """Catalogue name (``Medics Money``) for the lead's source slug."""
    return _clean(facts.get("source_name")) or _humanize_slug(facts.get("source"))


def _lead_source_page(facts: Mapping[str, Any]) -> Optional[str]:
    return _clean(facts.get("source_page")) or _clean(facts.get("submission_source_page"))


def _sector_label(value: Any) -> str:
    slug = _clean(value)
    if not slug:
        return _DASH
    return _SECTOR_LABELS.get(slug, slug)


def _profession_label(value: Any) -> Optional[str]:
    slug = _clean(value)
    if not slug:
        return None
    return _PROFESSION_LABELS.get(slug, _humanize_slug(slug) or slug)


def _service_labels(values: Any) -> List[str]:
    if not values:
        return []
    if isinstance(values, str):
        values = [values]
    labels: List[str] = []
    for raw in values:
        slug = _clean(raw)
        if not slug:
            continue
        labels.append(_SERVICE_LABELS.get(slug, slug))
    return labels


def _meeting_method_label(value: Any) -> Optional[str]:
    slug = _clean(value)
    if not slug:
        return None
    return _MEETING_METHOD_LABELS.get(slug, slug)


def _booking_status_label(value: Any) -> Optional[str]:
    slug = _clean(value)
    if not slug:
        return None
    return _BOOKING_STATUS_LABELS.get(slug, slug.capitalize())


def _to_uk(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    try:
        return value.astimezone(_DISPLAY_ZONE)
    except Exception:  # pragma: no cover - naive datetimes are stored as UTC
        return value


def _format_when(start: Any, end: Any) -> Optional[str]:
    """``Thursday 18 December 2026, 15:30 – 16:00 (UK time)``."""
    start_local = _to_uk(start)
    if start_local is None:
        return None
    start_text = start_local.strftime("%A %d %B %Y, %H:%M")
    end_local = _to_uk(end)
    if end_local is None:
        return f"{start_text} (UK time)"
    if end_local.date() == start_local.date():
        end_text = end_local.strftime("%H:%M")
    else:
        end_text = end_local.strftime("%A %d %B %Y, %H:%M")
    return f"{start_text} – {end_text} (UK time)"


def _format_duration(start: Any, end: Any) -> Optional[str]:
    if not isinstance(start, datetime) or not isinstance(end, datetime):
        return None
    minutes = int(round((end - start).total_seconds() / 60))
    if minutes <= 0:
        return None
    return f"{minutes} minutes"


def _format_datetime(value: Any) -> Optional[str]:
    local = _to_uk(value)
    if local is None:
        return None
    return local.strftime("%A %d %B %Y, %H:%M") + " (UK time)"


def _has_at_sign(value: str) -> bool:
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", value))


def _tel_href(value: str) -> Optional[str]:
    digits = re.sub(r"[^\d+]", "", value)
    return f"tel:{digits}" if len(digits) >= 7 else None


def _mailto_href(value: str) -> Optional[str]:
    return f"mailto:{value}" if _has_at_sign(value) else None


def _http_href(value: str) -> Optional[str]:
    return value if value.lower().startswith(("http://", "https://")) else None


def _row(label: str, value: Any, *, href: Optional[str] = None) -> Dict[str, str]:
    text = _value(value)
    row: Dict[str, str] = {"label": label, "value": text}
    if href and text != _DASH:
        row["href"] = href
    return row


def _crm_url(config: EmailConfig, path: str) -> str:
    return f"{(config.crm_base_url or '').rstrip('/')}{path}"


def _recipient_name(recipient: Mapping[str, Any]) -> str:
    """The staff member's name for the ``Dear {name},`` line."""
    return _clean(recipient.get("name")) or "Team"


def _recipient_email(recipient: Mapping[str, Any]) -> Optional[str]:
    email = _clean(recipient.get("email"))
    if not email or not _has_at_sign(email):
        return None
    return email


# --------------------------------------------------------------- rendering ---


def _render(
    *,
    to: str,
    recipient_name: str,
    subject: str,
    preheader: str,
    eyebrow: str,
    intro: str,
    rows: Sequence[Mapping[str, str]],
    cta_label: str,
    cta_url: str,
    config: EmailConfig,
) -> OutgoingEmail:
    """Render one message through the shared HTML template, plus its text twin."""
    text_lines = [f"Dear {recipient_name},", "", intro]
    text_lines.extend(f"{row['label']}: {row['value']}" for row in rows)
    text_lines.extend(["", f"{cta_label}: {cta_url}", "", _FOOTER_NOTE])

    html = _template_env.get_template("notification.html").render(
        subject=subject,
        preheader=preheader,
        logo_url=config.logo_url,
        logo_alt=_LOGO_ALT,
        eyebrow=eyebrow,
        recipient_name=recipient_name,
        intro=intro,
        rows=rows,
        cta_label=cta_label,
        cta_url=cta_url,
        footer_note=_FOOTER_NOTE,
        footer_signature=_FOOTER_SIGNATURE,
        footer_address=_FOOTER_ADDRESS,
    )
    return OutgoingEmail(
        to=to,
        subject=subject,
        text_body="\n".join(text_lines) + "\n",
        html_body=html,
    )


def _lead_intro(facts: Mapping[str, Any]) -> str:
    source = _lead_source_name(facts)
    if source:
        return f"A new client's contact from {source} has been created in CRM"
    return "A new client's contact has been created in CRM"


def _lead_rows(facts: Mapping[str, Any]) -> List[Dict[str, str]]:
    name = _display_name(facts)
    contact = _value(_phone(facts))
    email = _value(facts.get("email"))
    rows: List[Dict[str, str]] = [
        _row("Name", name),
        _row("Contact", contact, href=_tel_href(contact)),
        _row("Email", email, href=_mailto_href(email)),
        _row("Sector", _sector_label(facts.get("sector"))),
        _row("Source", _lead_source_page(facts)),
        _row("Lead Source", _lead_source_name(facts)),
        _row("Message", facts.get("message")),
    ]
    services = _service_labels(facts.get("services"))
    if services:
        rows.append(_row("Services", ", ".join(services)))
    return rows


def render_lead_created_email(
    recipient: Mapping[str, Any],
    facts: Mapping[str, Any],
    *,
    config: Optional[EmailConfig] = None,
) -> OutgoingEmail:
    """One admin/editor's copy of the new-lead email."""
    cfg = config or get_config().email
    to = _recipient_email(recipient)
    if not to:
        raise ValueError("recipient has no usable email address")

    name = _display_name(facts)
    rows = _lead_rows(facts)
    subject = f"New lead: {name}"
    return _render(
        to=to,
        recipient_name=_recipient_name(recipient),
        subject=subject,
        preheader=f"{subject} · {_lead_source_name(facts) or 'Website'}",
        eyebrow="New lead",
        intro=_lead_intro(facts),
        rows=rows,
        cta_label="View lead in CRM",
        cta_url=_crm_url(cfg, "/leads"),
        config=cfg,
    )


def _booking_intro(facts: Mapping[str, Any]) -> str:
    source = _lead_source_name(facts)
    if source:
        return f"A new online booking from {source} has been created in CRM"
    return "A new online booking has been created in CRM"


def _booking_rows(facts: Mapping[str, Any]) -> List[Dict[str, str]]:
    name = _display_name(facts)
    contact = _value(_phone(facts))
    email = _value(facts.get("email"))
    rows: List[Dict[str, str]] = [
        _row("Name", name),
        _row("Contact", contact, href=_tel_href(contact)),
        _row("Email", email, href=_mailto_href(email)),
        _row("Sector", _sector_label(facts.get("sector"))),
    ]
    profession = _profession_label(facts.get("profession"))
    if profession:
        rows.append(_row("Profession", profession))
    rows.extend(
        [
            _row("Source", _lead_source_page(facts)),
            _row("Lead Source", _lead_source_name(facts)),
            _row("Reference", facts.get("booking_ref")),
            _row("When", _format_when(facts.get("start_utc"), facts.get("end_utc"))),
            _row("Duration", _format_duration(facts.get("start_utc"), facts.get("end_utc"))),
            _row("Method", _meeting_method_label(facts.get("meeting_method"))),
            _row("Status", _booking_status_label(facts.get("status"))),
            _row(
                "Booked at",
                _format_datetime(facts.get("booked_at") or facts.get("created_at")),
            ),
        ]
    )
    join_url = _clean(facts.get("join_url"))
    if join_url:
        rows.append(_row("Join link", join_url, href=_http_href(join_url)))
    return rows


def render_booking_created_email(
    recipient: Mapping[str, Any],
    facts: Mapping[str, Any],
    *,
    config: Optional[EmailConfig] = None,
) -> OutgoingEmail:
    """One admin/editor's copy of the new-online-booking email.

    Questionnaire answers are deliberately not part of the email: the booking
    facts query does not read them and this renderer has no row for them.
    """
    cfg = config or get_config().email
    to = _recipient_email(recipient)
    if not to:
        raise ValueError("recipient has no usable email address")

    name = _display_name(facts)
    rows = _booking_rows(facts)
    subject = f"New online booking: {name}"
    return _render(
        to=to,
        recipient_name=_recipient_name(recipient),
        subject=subject,
        preheader=f"{subject} · {_lead_source_name(facts) or 'Website'}",
        eyebrow="New online booking",
        intro=_booking_intro(facts),
        rows=rows,
        cta_label="View booking in CRM",
        cta_url=_crm_url(cfg, "/bookings"),
        config=cfg,
    )


# ----------------------------------------------------------------- sending ---


def _unique_recipients(recipients: Sequence[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """Drop recipients without an address and de-duplicate by lower-cased email."""
    result: List[Mapping[str, Any]] = []
    seen = set()
    for recipient in recipients:
        email = _recipient_email(recipient)
        if not email:
            continue
        key = email.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(recipient)
    return result


def build_lead_created_emails(
    facts: Mapping[str, Any],
    recipients: Sequence[Mapping[str, Any]],
    *,
    config: Optional[EmailConfig] = None,
) -> List[OutgoingEmail]:
    cfg = config or get_config().email
    return [
        render_lead_created_email(recipient, facts, config=cfg)
        for recipient in _unique_recipients(recipients)
    ]


def build_booking_created_emails(
    facts: Mapping[str, Any],
    recipients: Sequence[Mapping[str, Any]],
    *,
    config: Optional[EmailConfig] = None,
) -> List[OutgoingEmail]:
    cfg = config or get_config().email
    return [
        render_booking_created_email(recipient, facts, config=cfg)
        for recipient in _unique_recipients(recipients)
    ]


async def send_lead_created_emails(
    facts: Mapping[str, Any],
    recipients: Sequence[Mapping[str, Any]],
    *,
    config: Optional[EmailConfig] = None,
) -> int:
    """Email every admin/editor about a new lead. Returns messages delivered."""
    try:
        cfg = config or get_config().email
        messages = build_lead_created_emails(facts, recipients, config=cfg)
        return await send_emails(messages, config=cfg)
    except Exception:  # noqa: BLE001 - email is a bonus, never a precondition
        logger.exception("Email: lead notification failed lead=%s", facts.get("id"))
        return 0


async def send_booking_created_emails(
    facts: Mapping[str, Any],
    recipients: Sequence[Mapping[str, Any]],
    *,
    config: Optional[EmailConfig] = None,
) -> int:
    """Email every admin/editor about a new online booking."""
    try:
        cfg = config or get_config().email
        messages = build_booking_created_emails(facts, recipients, config=cfg)
        return await send_emails(messages, config=cfg)
    except Exception:  # noqa: BLE001
        logger.exception(
            "Email: booking notification failed booking=%s", facts.get("id")
        )
        return 0


__all__ = [
    "build_booking_created_emails",
    "build_lead_created_emails",
    "render_booking_created_email",
    "render_lead_created_email",
    "send_booking_created_emails",
    "send_lead_created_emails",
]

"""Outbound email transport — Mailtrap for internal staff notifications.

Staff hear about new leads and online bookings through the CRM bell; email is
the second channel for people who are not sitting in the dashboard. Mailtrap's
free plan provides 1,000 emails/month and offers two ways in:

* **Email Sending API over HTTPS (default).** ``POST`` to
  ``https://send.api.mailtrap.io/api/send`` with an API token. This is the
  transport production uses because Railway disables outbound SMTP on Free,
  Trial and Hobby plans, which shows up as a connection timeout to
  ``live.smtp.mailtrap.io``. HTTPS (443) is never blocked.
* **SMTP (optional).** ``EMAIL_TRANSPORT=smtp`` keeps the ``aiosmtplib`` path
  for local development or hosts where outbound SMTP is allowed (e.g. Railway
  Pro). It shares the same ``EMAIL_SMTP_PASSWORD`` setting: a Mailtrap API token
  with sending permission is the SMTP password too.

Two rules shape this module:

* **Never raise.** Callers are post-commit notification helpers; a refused
  connection, a rejected token or a timed-out send must never fail the lead or
  the booking that triggered it. Failures are logged and the count of delivered
  messages is returned.
* **One batch, one session.** A new lead fans out to every admin and editor;
  the API sends the personalised messages concurrently, and the SMTP path
  opens a single connection and reuses it.

``EMAIL_ENABLED=false`` (the default) or missing credentials make
:func:`send_emails` a no-op, so local and test runs need no Mailtrap account.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Any, Dict, Optional, Sequence, Tuple

import aiosmtplib
import httpx

from backend.libs.common.config import EmailConfig, get_config

logger = logging.getLogger(__name__)

_DEFAULT_API_URL = "https://send.api.mailtrap.io/api/send"


@dataclass(frozen=True)
class OutgoingEmail:
    """One rendered message, ready to be handed to Mailtrap."""

    to: str
    subject: str
    text_body: str
    html_body: str


def _security_flags(security: str) -> Tuple[bool, bool]:
    """Map ``EMAIL_SMTP_SECURITY`` onto aiosmtplib's ``use_tls``/``start_tls``.

    aiosmtplib rejects both flags being true at once, so TLS-on-connect passes
    ``start_tls=False`` explicitly rather than leaving it ``None`` (which would
    try to upgrade a connection that is already encrypted).
    """
    if security == "ssl":
        return True, False
    if security == "none":
        return False, False
    return False, True


def _subject(message: OutgoingEmail) -> str:
    """Header folding turns newlines into a broken subject; flatten first."""
    return " ".join(message.subject.split())


def _build_message(message: OutgoingEmail, config: EmailConfig) -> EmailMessage:
    """Turn an :class:`OutgoingEmail` into a MIME message with a text + HTML pair."""
    email = EmailMessage()
    email["From"] = formataddr((config.from_name, config.from_email or ""))
    email["To"] = message.to
    email["Subject"] = _subject(message)
    email["Date"] = formatdate(localtime=True)
    domain = (config.from_email or "").partition("@")[2] or None
    email["Message-ID"] = make_msgid(domain=domain)
    email.set_content(message.text_body)
    email.add_alternative(message.html_body, subtype="html")
    return email


def _api_payload(message: OutgoingEmail, config: EmailConfig) -> Dict[str, Any]:
    """Mailtrap Email Sending API body for one recipient."""
    return {
        "from": {"email": config.from_email, "name": config.from_name},
        "to": [{"email": message.to}],
        "subject": _subject(message),
        "text": message.text_body,
        "html": message.html_body,
    }


def _settings(config: Optional[EmailConfig]) -> EmailConfig:
    return config if config is not None else get_config().email


async def _send_via_api(messages: Sequence[OutgoingEmail], config: EmailConfig) -> int:
    """Send every message over Mailtrap's HTTPS API, concurrently."""
    headers = {
        "Authorization": f"Bearer {config.smtp_password or ''}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    url = config.api_url or _DEFAULT_API_URL

    async with httpx.AsyncClient(timeout=config.timeout_seconds) as client:

        async def _deliver(message: OutgoingEmail) -> bool:
            try:
                response = await client.post(
                    url,
                    headers=headers,
                    json=_api_payload(message, config),
                )
            except Exception:  # noqa: BLE001 - one message failure must not stop the batch
                logger.exception(
                    "Email: Mailtrap API request failed recipient=%s subject=%r",
                    message.to,
                    message.subject,
                )
                return False

            try:
                body: Any = response.json()
            except Exception:  # noqa: BLE001 - non-JSON error page
                body = {}

            if response.is_success and not (
                isinstance(body, dict) and body.get("success") is False
            ):
                return True

            errors = body.get("errors", body) if isinstance(body, dict) else body
            logger.error(
                "Email: Mailtrap API rejected message recipient=%s status=%s errors=%s",
                message.to,
                response.status_code,
                errors,
            )
            return False

        results = await asyncio.gather(*(_deliver(message) for message in messages))

    sent = sum(1 for ok in results if ok)
    logger.info(
        "Email: delivered %s/%s message(s) via Mailtrap API", sent, len(messages)
    )
    return sent


async def _send_via_smtp(messages: Sequence[OutgoingEmail], config: EmailConfig) -> int:
    """Send every message over one SMTP session (optional transport)."""
    use_tls, start_tls = _security_flags(config.smtp_security)
    smtp: Optional[aiosmtplib.SMTP] = None
    try:
        smtp = aiosmtplib.SMTP(
            hostname=config.smtp_host,
            port=config.smtp_port,
            username=config.smtp_username,
            password=config.smtp_password,
            timeout=config.timeout_seconds,
            use_tls=use_tls,
            start_tls=start_tls,
        )
        await smtp.connect()
    except Exception:  # noqa: BLE001 - a notification must never break its caller
        logger.exception(
            "Email: SMTP connect failed host=%s port=%s security=%s "
            "(Railway blocks outbound SMTP on Free/Trial/Hobby plans; use EMAIL_TRANSPORT=api)",
            config.smtp_host,
            config.smtp_port,
            config.smtp_security,
        )
        return 0

    sent = 0
    try:
        for message in messages:
            try:
                await smtp.send_message(_build_message(message, config))
                sent += 1
            except Exception:  # noqa: BLE001
                logger.exception(
                    "Email: send failed recipient=%s subject=%r", message.to, message.subject
                )
    finally:
        try:
            await smtp.quit()
        except Exception:  # noqa: BLE001 - the session is already unusable
            logger.debug("Email: SMTP quit failed after batch", exc_info=True)

    logger.info(
        "Email: delivered %s/%s message(s) via SMTP %s",
        sent,
        len(messages),
        config.smtp_host,
    )
    return sent


async def send_emails(
    messages: Sequence[OutgoingEmail], *, config: Optional[EmailConfig] = None
) -> int:
    """Send ``messages`` through Mailtrap; return how many were accepted.

    The function is deliberately total: every failure path logs and returns the
    count sent so far, never an exception. Disabled or half-configured settings
    skip the batch silently (a warning is logged only when enabled-but-broken).
    """
    cfg = _settings(config)
    if not messages:
        return 0
    if not cfg.enabled:
        return 0
    if not cfg.is_configured:
        logger.warning(
            "Email: EMAIL_ENABLED is true but Mailtrap credentials are incomplete "
            "(EMAIL_SMTP_PASSWORD token + EMAIL_FROM_EMAIL); skipped %s message(s)",
            len(messages),
        )
        return 0

    pending = [message for message in messages if (message.to or "").strip()]
    if not pending:
        return 0

    if cfg.transport == "smtp":
        return await _send_via_smtp(pending, cfg)
    return await _send_via_api(pending, cfg)


def describe_settings(config: EmailConfig) -> Dict[str, object]:
    """Non-secret snapshot for startup logs and health checks."""
    snapshot: Dict[str, object] = {
        "enabled": config.enabled,
        "configured": config.is_configured,
        "transport": config.transport,
        "from_email": config.from_email,
        "from_name": config.from_name,
    }
    if config.transport == "smtp":
        snapshot.update(
            {
                "host": config.smtp_host,
                "port": config.smtp_port,
                "security": config.smtp_security,
            }
        )
    else:
        snapshot["api_url"] = config.api_url
    return snapshot


__all__ = [
    "OutgoingEmail",
    "describe_settings",
    "send_emails",
]

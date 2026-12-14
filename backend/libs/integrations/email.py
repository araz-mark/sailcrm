"""Outbound email transport — Mailtrap SMTP for internal staff notifications.

Staff hear about new leads and online bookings through the CRM bell; email is
the second channel for people who are not sitting in the dashboard. Mailtrap's
free plan provides 1,000 emails/month and accepts mail over plain SMTP, so the
transport is a thin wrapper over ``aiosmtplib`` with no vendor SDK.

Two rules shape this module:

* **Never raise.** Callers are post-commit notification helpers; a refused
  connection, a rejected login or a timed-out send must never fail the lead or
  the booking that triggered it. Failures are logged and the count of delivered
  messages is returned.
* **One connection per batch.** A lead/store update fans out to every admin and
  editor; opening one SMTP session and sending each personalised message over
  it keeps the round trips to one handshake and stays well inside the free
  plan's limits.

``EMAIL_ENABLED=false`` (the default) or missing credentials make
:func:`send_emails` a no-op, so local and test runs need no Mailtrap account.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Dict, Optional, Sequence, Tuple

import aiosmtplib

from backend.libs.common.config import EmailConfig, get_config

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OutgoingEmail:
    """One rendered message, ready to be handed to the SMTP server."""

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


def _build_message(message: OutgoingEmail, config: EmailConfig) -> EmailMessage:
    """Turn an :class:`OutgoingEmail` into a MIME message with a text + HTML pair."""
    email = EmailMessage()
    email["From"] = formataddr((config.from_name, config.from_email or ""))
    email["To"] = message.to
    # Header folding turns newlines into a broken subject; flatten first.
    email["Subject"] = " ".join(message.subject.split())
    email["Date"] = formatdate(localtime=True)
    domain = (config.from_email or "").partition("@")[2] or None
    email["Message-ID"] = make_msgid(domain=domain)
    email.set_content(message.text_body)
    email.add_alternative(message.html_body, subtype="html")
    return email


def _settings(config: Optional[EmailConfig]) -> EmailConfig:
    return config if config is not None else get_config().email


async def send_emails(
    messages: Sequence[OutgoingEmail], *, config: Optional[EmailConfig] = None
) -> int:
    """Send ``messages`` over one SMTP connection; return how many were accepted.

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
            "Email: EMAIL_ENABLED is true but SMTP settings are incomplete; "
            "skipped %s message(s)",
            len(messages),
        )
        return 0

    pending = [message for message in messages if (message.to or "").strip()]
    if not pending:
        return 0

    use_tls, start_tls = _security_flags(cfg.smtp_security)
    smtp: Optional[aiosmtplib.SMTP] = None
    try:
        smtp = aiosmtplib.SMTP(
            hostname=cfg.smtp_host,
            port=cfg.smtp_port,
            username=cfg.smtp_username,
            password=cfg.smtp_password,
            timeout=cfg.timeout_seconds,
            use_tls=use_tls,
            start_tls=start_tls,
        )
        await smtp.connect()
    except Exception:  # noqa: BLE001 - a notification must never break its caller
        logger.exception(
            "Email: SMTP connect failed host=%s port=%s security=%s",
            cfg.smtp_host,
            cfg.smtp_port,
            cfg.smtp_security,
        )
        return 0

    sent = 0
    try:
        for message in pending:
            try:
                await smtp.send_message(_build_message(message, cfg))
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
        "Email: delivered %s/%s message(s) via %s", sent, len(pending), cfg.smtp_host
    )
    return sent


def describe_settings(config: EmailConfig) -> Dict[str, object]:
    """Non-secret snapshot for startup logs and health checks."""
    return {
        "enabled": config.enabled,
        "configured": config.is_configured,
        "host": config.smtp_host,
        "port": config.smtp_port,
        "security": config.smtp_security,
        "from_email": config.from_email,
        "from_name": config.from_name,
    }


__all__ = [
    "OutgoingEmail",
    "describe_settings",
    "send_emails",
]

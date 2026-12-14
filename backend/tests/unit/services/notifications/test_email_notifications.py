"""Staff email notifications for new leads and online bookings.

The email is the second channel for the CRM bell and has to stay truthful to
it: same audience (active admins and editors), same event moment, lead/user
content escaped in HTML, and booking emails without the visitor's questionnaire
answers. The transport tests pin the two safety rules — a broken Mailtrap
setup never raises into intake/booking, and a disabled switch opens no socket.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List

import pytest
from pydantic import ValidationError

from backend.libs.common.config import EmailConfig
from backend.libs.integrations import email as email_transport
from backend.libs.integrations.email import OutgoingEmail, send_emails
from backend.services.notifications.src.services import email_service

# The repo runs pytest-asyncio in strict mode, so every module says so itself.
pytestmark = pytest.mark.asyncio


def _config(**overrides: Any) -> EmailConfig:
    """SMTP-shaped config; the transport tests pin ``EMAIL_TRANSPORT=smtp``."""
    values: Dict[str, Any] = {
        "enabled": True,
        "transport": "smtp",
        "smtp_host": "sandbox.smtp.mailtrap.io",
        "smtp_port": 2525,
        "smtp_security": "starttls",
        "smtp_username": "mailtrap-user",
        "smtp_password": "mailtrap-pass",
        "from_email": "no-reply@sial-accountants.co.uk",
        "from_name": "Sial Accountants",
        "crm_base_url": "https://crm.sial-accountants.co.uk",
        "logo_url": "https://sial-accountants.co.uk/assets/img/logo-sial.png",
    }
    values.update(overrides)
    return EmailConfig(**values)


def _api_config(**overrides: Any) -> EmailConfig:
    """HTTPS API config — only a Mailtrap token and a From address are needed."""
    values: Dict[str, Any] = {
        "enabled": True,
        "transport": "api",
        "api_url": "https://send.api.mailtrap.io/api/send",
        "smtp_password": "mailtrap-api-token",
        "from_email": "no-reply@notify.sial-accountants.co.uk",
        "from_name": "Sial Accountants",
        "crm_base_url": "https://crm.sial-accountants.co.uk",
        "logo_url": "https://sial-accountants.co.uk/assets/img/logo-sial.png",
    }
    values.update(overrides)
    return EmailConfig(**values)


RECIPIENT = {"id": "user-1", "name": "Ali Raza", "email": "ali@sial-accountants.co.uk"}

# The example lead from the product brief, with the fields the bell query
# (`_lead_facts`) returns.
LEAD_FACTS: Dict[str, Any] = {
    "id": "lead-1",
    "submission_id": "sub-1",
    "first_name": "Catriona",
    "last_name": "Munro",
    "email": "catriona_munro1@yahoo.co.uk",
    "telephone": "+447854496523",
    "telephone_raw": "07854 496523",
    "sector": "medical-gp",
    "source_page": "",
    "submission_source_page": "",
    "source": "medics_money",
    "source_name": "Medics Money",
    "message": "GP locum accounts, McCloud NHS Pension Tax support, Self-assessment",
    "services": ["locum-gp-accounts", "nhs-pension", "self-assessment-tax-return"],
    "business_name": None,
    "practice_name": None,
}


def _booking_facts(**overrides: Any) -> Dict[str, Any]:
    # December is GMT, so UK wall time equals UTC. 18 Dec 2026 is a Friday and
    # 14 Dec 2026 is a Monday.
    values: Dict[str, Any] = {
        "id": "booking-1",
        "booking_ref": "SIAL-261218-K7QP2M",
        "lead_id": "lead-1",
        "first_name": "Catriona",
        "last_name": "Munro",
        "email": "catriona_munro1@yahoo.co.uk",
        "telephone": "+447854496523",
        "telephone_raw": "07854 496523",
        "sector": "medical-gp",
        "profession": "locum-gp",
        "source_page": "/book-a-call/",
        "source": "website_online_meeting",
        "source_name": "Website - Online Meeting",
        "start_utc": datetime(2026, 12, 18, 15, 30, tzinfo=timezone.utc),
        "end_utc": datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc),
        "meeting_method": "teams",
        "status": "booked",
        "join_url": "https://teams.microsoft.com/l/meetup-join/abc123",
        "booked_at": datetime(2026, 12, 14, 10, 5, tzinfo=timezone.utc),
        "business_name": None,
        "practice_name": None,
    }
    values.update(overrides)
    return values


class _FakeSMTP:
    """Records the constructor kwargs and every message sent over one session."""

    instances: List["_FakeSMTP"] = []

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.connected = False
        self.quit_called = False
        self.messages: List[Any] = []
        _FakeSMTP.instances.append(self)

    async def connect(self) -> None:
        self.connected = True

    async def send_message(self, message: Any) -> None:
        self.messages.append(message)

    async def quit(self) -> None:
        self.quit_called = True


class _FakeResponse:
    def __init__(self, status_code: int = 200, body: Any = None) -> None:
        self.status_code = status_code
        self._body = body if body is not None else {
            "success": True,
            "message_ids": ["msg-1"],
        }

    @property
    def is_success(self) -> bool:
        return 200 <= self.status_code < 300

    def json(self) -> Any:
        return self._body


class _FakeAsyncClient:
    """Records every Mailtrap API POST made through one client instance."""

    instances: List["_FakeAsyncClient"] = []
    response: Any = None
    raise_on_post: Exception | None = None

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.posts: List[Dict[str, Any]] = []
        _FakeAsyncClient.instances.append(self)

    async def __aenter__(self) -> "_FakeAsyncClient":
        return self

    async def __aexit__(self, *_exc: Any) -> bool:
        return False

    async def post(
        self, url: str, *, headers: Any = None, json: Any = None
    ) -> _FakeResponse:
        if _FakeAsyncClient.raise_on_post is not None:
            raise _FakeAsyncClient.raise_on_post
        self.posts.append({"url": url, "headers": headers, "json": json})
        return _FakeAsyncClient.response or _FakeResponse()


@pytest.fixture(autouse=True)
def _reset_fake_smtp() -> None:
    _FakeSMTP.instances.clear()
    _FakeAsyncClient.instances.clear()
    _FakeAsyncClient.response = None
    _FakeAsyncClient.raise_on_post = None


# ------------------------------------------------------------------ lead -----


async def test_lead_email_matches_the_staff_format() -> None:
    message = email_service.render_lead_created_email(
        RECIPIENT, LEAD_FACTS, config=_config()
    )

    assert message.to == "ali@sial-accountants.co.uk"
    assert message.subject == "New lead: Catriona Munro"
    assert message.text_body.splitlines() == [
        "Dear Ali Raza,",
        "",
        "A new client's contact from Medics Money has been created in CRM",
        "Name: Catriona Munro",
        "Contact: 07854 496523",
        "Email: catriona_munro1@yahoo.co.uk",
        "Sector: Medical / GP",
        "Source: —",
        "Lead Source: Medics Money",
        "Message: GP locum accounts, McCloud NHS Pension Tax support, Self-assessment",
        "Services: Locum GP accounts, NHS pension, Self Assessment tax return",
        "",
        "View lead in CRM: https://crm.sial-accountants.co.uk/leads",
        "",
        "This is an automated notification from the Sial Accountants CRM. "
        "Please do not reply to this email.",
    ]

    html = message.html_body
    # Sial logo, CRM deep link and the contact rows are present in the HTML.
    assert "https://sial-accountants.co.uk/assets/img/logo-sial.png" in html
    assert 'alt="SIAL Accountants"' in html
    assert "Dear Ali Raza," in html
    assert "A new client&#39;s contact from Medics Money has been created in CRM" in html
    assert "Catriona Munro" in html
    assert "07854 496523" in html
    assert 'href="mailto:catriona_munro1@yahoo.co.uk"' in html
    assert 'href="tel:07854496523"' in html
    assert "Medical / GP" in html
    assert "https://crm.sial-accountants.co.uk/leads" in html


async def test_lead_email_escapes_client_content_in_html() -> None:
    facts = {
        **LEAD_FACTS,
        "first_name": "<b>Catriona</b>",
        "last_name": "Munro",
        "message": '<script>alert("x")</script> & "quoted"',
    }
    message = email_service.render_lead_created_email(RECIPIENT, facts, config=_config())

    # The HTML part is escaped; the plain-text part keeps the raw text.
    assert "<script>alert" not in message.html_body
    assert "&lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;" in message.html_body
    assert "&lt;b&gt;Catriona&lt;/b&gt;" in message.html_body
    assert '<script>alert("x")</script>' in message.text_body


async def test_lead_email_without_source_omits_from_clause() -> None:
    facts = {**LEAD_FACTS, "source": None, "source_name": None}
    message = email_service.render_lead_created_email(RECIPIENT, facts, config=_config())

    assert "A new client's contact has been created in CRM" in message.text_body
    assert "Lead Source: —" in message.text_body


async def test_lead_emails_fan_out_once_per_recipient_and_skip_missing_address() -> None:
    recipients = [
        RECIPIENT,
        {"id": "user-2", "name": "Sam Editor", "email": "sam@sial-accountants.co.uk"},
        {"id": "user-3", "name": "Duplicate", "email": "ALI@sial-accountants.co.uk"},
        {"id": "user-4", "name": "No Address", "email": ""},
        {"id": "user-5", "name": "No Name", "email": None},
    ]
    messages = email_service.build_lead_created_emails(
        LEAD_FACTS, recipients, config=_config()
    )

    assert [message.to for message in messages] == [
        "ali@sial-accountants.co.uk",
        "sam@sial-accountants.co.uk",
    ]
    assert "Dear Sam Editor," in messages[1].text_body


# --------------------------------------------------------------- booking -----


async def test_booking_email_lists_meeting_details_without_answers() -> None:
    facts = _booking_facts(
        answers={"current_accountant_status": "Secret answer that must not leak"}
    )
    message = email_service.render_booking_created_email(
        RECIPIENT, facts, config=_config()
    )

    assert message.subject == "New online booking: Catriona Munro"
    text = message.text_body
    assert (
        "A new online booking from Website - Online Meeting has been created in CRM"
        in text
    )
    assert "Name: Catriona Munro" in text
    assert "Email: catriona_munro1@yahoo.co.uk" in text
    assert "Contact: 07854 496523" in text
    assert "Sector: Medical / GP" in text
    assert "Profession: Locum GP" in text
    assert "Source: /book-a-call/" in text
    assert "Lead Source: Website - Online Meeting" in text
    assert "Reference: SIAL-261218-K7QP2M" in text
    assert "When: Friday 18 December 2026, 15:30 – 16:00 (UK time)" in text
    assert "Duration: 30 minutes" in text
    assert "Method: Microsoft Teams" in text
    assert "Status: Booked" in text
    assert "Booked at: Monday 14 December 2026, 10:05 (UK time)" in text
    assert "Join link: https://teams.microsoft.com/l/meetup-join/abc123" in text
    assert "View booking in CRM: https://crm.sial-accountants.co.uk/bookings" in text

    # Questionnaire answers stay in the CRM, in both MIME parts.
    assert "Secret answer" not in text
    assert "current_accountant_status" not in text
    assert "Secret answer" not in message.html_body
    assert 'href="https://teams.microsoft.com/l/meetup-join/abc123"' in message.html_body

    # The lead Created row is not part of the booking email's vocabulary.
    assert "Message:" not in text
    assert "Services:" not in text


async def test_booking_email_handles_missing_optional_facts() -> None:
    facts = _booking_facts(
        join_url=None,
        profession=None,
        telephone_raw=None,
        telephone=None,
        source_page="",
        source=None,
        source_name=None,
    )
    message = email_service.render_booking_created_email(
        RECIPIENT, facts, config=_config()
    )

    assert "A new online booking has been created in CRM" in message.text_body
    assert "Contact: —" in message.text_body
    assert "Join link" not in message.text_body
    assert "Profession" not in message.text_body
    assert 'href="tel:' not in message.html_body


# ------------------------------------------------------------- transport -----


async def test_send_emails_uses_one_connection_and_builds_multipart_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(email_transport.aiosmtplib, "SMTP", _FakeSMTP)
    messages = [
        OutgoingEmail(
            to="ali@sial-accountants.co.uk",
            subject="New lead: Catriona Munro",
            text_body="Dear Ali Raza,\n\nPlain body\n",
            html_body="<html><body><p>HTML body</p></body></html>",
        ),
        OutgoingEmail(
            to="sam@sial-accountants.co.uk",
            subject="New lead: Catriona Munro",
            text_body="Dear Sam Editor,\n\nPlain body\n",
            html_body="<html><body><p>HTML body</p></body></html>",
        ),
    ]

    sent = await send_emails(messages, config=_config())

    assert sent == 2
    assert len(_FakeSMTP.instances) == 1
    session = _FakeSMTP.instances[0]
    assert session.connected is True
    assert session.quit_called is True
    assert session.kwargs["hostname"] == "sandbox.smtp.mailtrap.io"
    assert session.kwargs["port"] == 2525
    assert session.kwargs["username"] == "mailtrap-user"
    assert session.kwargs["password"] == "mailtrap-pass"
    assert session.kwargs["use_tls"] is False
    assert session.kwargs["start_tls"] is True

    first = session.messages[0]
    assert first["To"] == "ali@sial-accountants.co.uk"
    assert "Sial Accountants" in first["From"]
    assert "no-reply@sial-accountants.co.uk" in first["From"]
    assert first["Subject"] == "New lead: Catriona Munro"
    assert first["Message-ID"].endswith("@sial-accountants.co.uk>")
    assert "Plain body" in first.get_body(preferencelist=("plain",)).get_content()
    assert "HTML body" in first.get_body(preferencelist=("html",)).get_content()


async def test_send_emails_uses_ssl_mode_for_port_465(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(email_transport.aiosmtplib, "SMTP", _FakeSMTP)
    messages = [
        OutgoingEmail(to="a@b.co", subject="Hi", text_body="t", html_body="<p>h</p>")
    ]

    await send_emails(messages, config=_config(smtp_port=465, smtp_security="ssl"))

    kwargs = _FakeSMTP.instances[0].kwargs
    assert kwargs["use_tls"] is True
    assert kwargs["start_tls"] is False


async def test_send_emails_is_a_no_op_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail(**_kwargs: Any) -> Any:  # pragma: no cover - must never be called
        raise AssertionError("SMTP must not be contacted when email is disabled")

    monkeypatch.setattr(email_transport.aiosmtplib, "SMTP", _fail)
    messages = [
        OutgoingEmail(to="a@b.co", subject="Hi", text_body="t", html_body="<p>h</p>")
    ]

    assert await send_emails(messages, config=_config(enabled=False)) == 0


async def test_send_emails_skips_when_enabled_but_not_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail(**_kwargs: Any) -> Any:  # pragma: no cover - must never be called
        raise AssertionError("SMTP must not be contacted without credentials")

    monkeypatch.setattr(email_transport.aiosmtplib, "SMTP", _fail)
    messages = [
        OutgoingEmail(to="a@b.co", subject="Hi", text_body="t", html_body="<p>h</p>")
    ]

    assert await send_emails(messages, config=_config(smtp_password=None)) == 0


async def test_smtp_failure_never_raises_into_the_caller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _BrokenSMTP:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def connect(self) -> None:
            raise OSError("Mailtrap unreachable")

    monkeypatch.setattr(email_transport.aiosmtplib, "SMTP", _BrokenSMTP)
    messages = [
        OutgoingEmail(to="a@b.co", subject="Hi", text_body="t", html_body="<p>h</p>")
    ]

    assert await send_emails(messages, config=_config()) == 0


async def test_send_emails_posts_to_mailtrap_api_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(email_transport.httpx, "AsyncClient", _FakeAsyncClient)
    messages = [
        OutgoingEmail(
            to="ali@sial-accountants.co.uk",
            subject="New lead: Catriona Munro",
            text_body="Dear Ali Raza,\n\nPlain body",
            html_body="<html><body><p>HTML body</p></body></html>",
        ),
        OutgoingEmail(
            to="sam@sial-accountants.co.uk",
            subject="New lead: Catriona Munro",
            text_body="Dear Sam Editor,\n\nPlain body",
            html_body="<html><body><p>HTML body</p></body></html>",
        ),
    ]

    sent = await send_emails(messages, config=_api_config())

    assert sent == 2
    assert len(_FakeAsyncClient.instances) == 1
    client = _FakeAsyncClient.instances[0]
    assert client.kwargs["timeout"] == 8.0
    assert [post["json"]["to"] for post in client.posts] == [
        [{"email": "ali@sial-accountants.co.uk"}],
        [{"email": "sam@sial-accountants.co.uk"}],
    ]
    for post in client.posts:
        assert post["url"] == "https://send.api.mailtrap.io/api/send"
        assert post["headers"]["Authorization"] == "Bearer mailtrap-api-token"
        payload = post["json"]
        assert payload["from"] == {
            "email": "no-reply@notify.sial-accountants.co.uk",
            "name": "Sial Accountants",
        }
        assert payload["subject"] == "New lead: Catriona Munro"
        assert "Plain body" in payload["text"]
        assert "HTML body" in payload["html"]
    # The API path never opens an SMTP connection.
    assert _FakeSMTP.instances == []


async def test_api_transport_is_the_default_and_never_touches_smtp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail(**_kwargs: Any) -> Any:  # pragma: no cover - must never be called
        raise AssertionError("SMTP must not be contacted when transport is api")

    monkeypatch.setattr(email_transport.aiosmtplib, "SMTP", _fail)
    monkeypatch.setattr(email_transport.httpx, "AsyncClient", _FakeAsyncClient)
    # Only the fields production already sets: token + from email.
    config = EmailConfig(
        enabled=True,
        smtp_password="mailtrap-api-token",
        from_email="no-reply@notify.sial-accountants.co.uk",
    )
    assert config.transport == "api"
    assert config.is_configured is True
    messages = [
        OutgoingEmail(to="a@b.co", subject="Hi", text_body="t", html_body="<p>h</p>")
    ]

    assert await send_emails(messages, config=config) == 1


async def test_api_rejection_returns_zero_without_raising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(email_transport.httpx, "AsyncClient", _FakeAsyncClient)
    _FakeAsyncClient.response = _FakeResponse(
        status_code=401,
        body={"success": False, "errors": ["Unauthorized"]},
    )
    messages = [
        OutgoingEmail(to="a@b.co", subject="Hi", text_body="t", html_body="<p>h</p>")
    ]

    assert await send_emails(messages, config=_api_config()) == 0


async def test_api_request_failure_never_raises_into_the_caller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(email_transport.httpx, "AsyncClient", _FakeAsyncClient)
    _FakeAsyncClient.raise_on_post = RuntimeError("Mailtrap unreachable")
    messages = [
        OutgoingEmail(to="a@b.co", subject="Hi", text_body="t", html_body="<p>h</p>")
    ]

    assert await send_emails(messages, config=_api_config()) == 0


async def test_notification_helpers_send_and_return_delivery_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(email_transport.aiosmtplib, "SMTP", _FakeSMTP)
    config = _config()
    recipients = [
        RECIPIENT,
        {"id": "user-2", "name": "Sam Editor", "email": "sam@sial-accountants.co.uk"},
    ]

    assert (
        await email_service.send_lead_created_emails(
            LEAD_FACTS, recipients, config=config
        )
        == 2
    )
    assert (
        await email_service.send_booking_created_emails(
            _booking_facts(), recipients, config=config
        )
        == 2
    )
    # One SMTP session per batch.
    assert len(_FakeSMTP.instances) == 2
    subjects = [m["Subject"] for session in _FakeSMTP.instances for m in session.messages]
    assert subjects.count("New lead: Catriona Munro") == 2
    assert subjects.count("New online booking: Catriona Munro") == 2


# ---------------------------------------------------------------- config -----


async def test_email_config_defaults_to_disabled_and_requires_full_credentials() -> None:
    defaults = EmailConfig(
        enabled=False,
        smtp_host=None,
        smtp_username=None,
        smtp_password=None,
        from_email=None,
    )
    assert defaults.enabled is False
    assert defaults.transport == "api"
    assert defaults.api_url == "https://send.api.mailtrap.io/api/send"
    assert defaults.is_configured is False

    configured = _config()
    assert configured.is_configured is True

    api_configured = _api_config()
    assert api_configured.is_configured is True

    # SMTP still needs host + username on top of the token and from address.
    smtp_missing_host = _config(smtp_host="", smtp_username="")
    assert smtp_missing_host.is_configured is False

    with pytest.raises(ValidationError):
        EmailConfig(smtp_security="tls")

    with pytest.raises(ValidationError):
        EmailConfig(transport="carrier-pigeon")

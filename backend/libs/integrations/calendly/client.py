"""Thin async client for the Calendly Scheduling API.

No SDK: the surface we need is a small handful of calls (BookCallStrategy.md §7.1)
— the booking flow (availability, invitee, event) plus the post-launch sync
(scheduled events, invitees, cancellation, webhook subscriptions) — and a
dependency would hide the two constraints that actually shape the booking flow:

* availability windows are at most 31 days and ``start_time`` must be strictly
  in the future (Calendly answers 400 "start_time must be in the future" for
  anything else), and there is no keyset pagination on the availability feed;
* ``POST /invitees`` only accepts a ``start_time`` that Calendly itself returned,
  and ``location`` may only name a kind configured **on that event type** — an
  unavailable kind answers ``400``. That single case is what
  ``CalendlyLocationKindError`` exists for, so the booking service can retry once
  without a location and record ``location_fallback`` instead of failing the
  visitor's booking.

The Personal Access Token lives in ``CalendlyConfig`` and never leaves the
server. Nothing in this module logs the token, request bodies or Calendly's raw
response body — only the path, the status and Calendly's error title.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional

import httpx

from backend.libs.common.config import CalendlyConfig, get_config

logger = logging.getLogger(__name__)

BASE_URL = "https://api.calendly.com"

# Calendly's hard window for ``event_type_available_times``.
MAX_AVAILABILITY_DAYS = 31

# Calendly compares ``start_time`` against its own clock when it parses the
# request, so "now" is already in the past on arrival. 90 seconds absorbs the
# round trip without hiding a bookable slot: slots sit on minute boundaries.
_MIN_START_LEAD = timedelta(seconds=90)

# Calendly's 400 titles we map explicitly (§7.1). Everything else is passed on
# as a generic validation error so the visitor-facing envelope stays ours.
_LOCATION_KIND_HINT = "location kind is not configured"
_PAYMENT_REQUIRED_HINT = "requires payment"


class CalendlyError(Exception):
    """Base class for every Calendly failure the booking service handles."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        title: Optional[str] = None,
        error_code: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        # Calendly's own machine-readable title, kept for logs and raw_response.
        self.title = title
        # Our short code, so callers never string-match on a message.
        self.error_code = error_code or "CALENDLY_ERROR"


class CalendlyAuthError(CalendlyError):
    """The token is missing, expired or lacks the required scope."""


class CalendlyNotFoundError(CalendlyError):
    """The event type, event or invitee URI does not resolve."""


class CalendlyRateLimitError(CalendlyError):
    """Calendly answered 429."""


class CalendlyUnavailableError(CalendlyError):
    """Network failure, timeout or 5xx — the calendar could not be read."""


class CalendlyValidationError(CalendlyError):
    """Calendly rejected the request as invalid (400)."""


class CalendlyConflictError(CalendlyError):
    """Calendly answered 409 — the resource already exists.

    ``POST /webhook_subscriptions`` returns this when a subscription for the
    same callback URL is already registered, which the setup script treats as
    success rather than an error.
    """


class CalendlyLocationKindError(CalendlyValidationError):
    """The requested location kind is not configured on this event type.

    The booking service catches this, retries the invitee without ``location``
    and sets ``bookings.location_fallback`` so staff know before dialling.
    """


def location_for_method(method: str, config: Optional[CalendlyConfig] = None) -> Optional[Dict[str, str]]:
    """Map our meeting method to Calendly's ``location`` object (§7.3).

    ``None`` means "send no location and use the event type's default". Only the
    conference kinds get just ``kind`` — Calendly mints the join link. A phone
    method returns ``None`` when ``CALENDLY_LOCATION_PHONE`` is blank, which is
    the documented fallback rather than a half-configured booking.
    """
    settings = config or get_config().calendly
    method = (method or "").strip().lower()

    if method == "zoom":
        kind = (settings.location_zoom or "").strip()
    elif method in {"teams", "microsoft_teams"}:
        kind = (settings.location_teams or "").strip()
    elif method == "phone":
        kind = (settings.location_phone or "").strip()
    else:
        kind = ""

    if not kind:
        return None
    if kind in {"inbound_call", "custom"}:
        value = (settings.location_phone_value or "").strip()
        return {"kind": kind, "location": value} if value else {"kind": kind}
    if kind == "outbound_call":
        # Calendly dials the *invitee's* number, which ``POST /invitees`` cannot
        # supply (it is a booking-page field). Sending the kind alone would answer
        # 400 on every phone booking, so treat it as unmapped and let
        # ``bookings.location_fallback`` record that staff must telephone instead.
        logger.warning("calendly.location_phone_unusable kind=outbound_call")
        return None
    return {"kind": kind}


def _utc_iso(value: datetime) -> str:
    """Calendly wants UTC with a ``Z`` suffix, never a local offset.

    Microseconds are dropped: they are rejected in some windows and add nothing
    to a boundary-aligned slot time.
    """
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return (
        value.astimezone(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


class CalendlyClient:
    """Authenticated Calendly calls used by the booking service and the probe.

    The client is async because the gateway is async; it can be constructed with
    an existing ``httpx.AsyncClient`` (tests, the probe) or own one. Always close
    it: either ``async with CalendlyClient(...)`` or ``await client.aclose()``.
    """

    def __init__(
        self,
        config: Optional[CalendlyConfig] = None,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
        base_url: str = BASE_URL,
    ) -> None:
        self._config = config or get_config().calendly
        self._base_url = base_url.rstrip("/")
        self._http = http_client
        self._owns_http = http_client is None

    # ------------------------------------------------------------------ setup --
    @property
    def config(self) -> CalendlyConfig:
        return self._config

    def _ensure_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(self._config.request_timeout_seconds),
                headers={
                    "Authorization": f"Bearer {self._token()}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
        return self._http

    def _token(self) -> str:
        token = (self._config.api_token or "").strip()
        if not token:
            raise CalendlyAuthError(
                "CALENDLY_API_TOKEN is not set", error_code="CALENDLY_NOT_CONFIGURED"
            )
        return token

    async def __aenter__(self) -> "CalendlyClient":
        self._ensure_http()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._http is not None and self._owns_http:
            await self._http.aclose()
            self._http = None

    # --------------------------------------------------------------- plumbing --
    async def _request(
        self,
        method: str,
        path_or_url: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        client = self._ensure_http()
        url = path_or_url
        if not url.startswith("http"):
            url = f"{self._base_url}{path_or_url}"

        try:
            response = await client.request(method, url, params=params, json=json)
        except httpx.TimeoutException as exc:
            logger.warning("calendly.timeout path=%s", url.split("?")[0])
            raise CalendlyUnavailableError(
                "Calendly did not answer in time", error_code="CALENDLY_TIMEOUT"
            ) from exc
        except httpx.HTTPError as exc:
            logger.warning("calendly.transport_error path=%s", url.split("?")[0])
            raise CalendlyUnavailableError(
                "Calendly could not be reached", error_code="CALENDLY_UNREACHABLE"
            ) from exc

        status = response.status_code
        if status < 400:
            if not response.content:
                return {}
            try:
                return response.json()
            except ValueError as exc:
                raise CalendlyUnavailableError(
                    "Calendly returned an unreadable body",
                    status_code=status,
                    error_code="CALENDLY_BAD_RESPONSE",
                ) from exc

        title, message = self._error_fields(response)
        # Log the title only: bodies can echo the invitee's email address.
        logger.warning(
            "calendly.request_failed status=%s title=%s path=%s",
            status,
            title,
            url.split("?")[0],
        )

        if status in (401, 403):
            raise CalendlyAuthError(
                message or "Calendly rejected the token",
                status_code=status,
                title=title,
                error_code="CALENDLY_UNAUTHORISED",
            )
        if status == 404:
            raise CalendlyNotFoundError(
                message or "Calendly resource not found",
                status_code=status,
                title=title,
                error_code="CALENDLY_NOT_FOUND",
            )
        if status == 409:
            raise CalendlyConflictError(
                message or "Calendly resource already exists",
                status_code=status,
                title=title,
                error_code="CALENDLY_CONFLICT",
            )
        if status == 429:
            raise CalendlyRateLimitError(
                message or "Calendly rate limit reached",
                status_code=status,
                title=title,
                error_code="CALENDLY_RATE_LIMITED",
            )
        if status >= 500:
            raise CalendlyUnavailableError(
                message or "Calendly is unavailable",
                status_code=status,
                title=title,
                error_code="CALENDLY_UNAVAILABLE",
            )

        haystack = f"{title or ''} {message or ''}".lower()
        if _LOCATION_KIND_HINT in haystack:
            raise CalendlyLocationKindError(
                message or "Location kind is not configured for this event type",
                status_code=status,
                title=title,
                error_code="CALENDLY_LOCATION_KIND",
            )
        if _PAYMENT_REQUIRED_HINT in haystack:
            # A configuration error, never a visitor-facing message: the event
            # type must be changed in Calendly, not in the wizard.
            raise CalendlyValidationError(
                "Event types that require payment cannot be scheduled via the API",
                status_code=status,
                title=title,
                error_code="CALENDLY_EVENT_TYPE_NOT_BOOKABLE",
            )
        raise CalendlyValidationError(
            message or "Calendly rejected the request",
            status_code=status,
            title=title,
            error_code="CALENDLY_VALIDATION",
        )

    @staticmethod
    def _error_fields(response: httpx.Response) -> tuple[str, str]:
        """Pull ``title``/``message`` out of Calendly's error envelope."""
        try:
            payload = response.json()
        except ValueError:
            return "", ""
        if not isinstance(payload, dict):
            return "", ""
        title = str(payload.get("title") or "").strip()
        message = str(payload.get("message") or "").strip()
        # Some errors nest the useful sentence in ``details``.
        details = payload.get("details")
        if isinstance(details, list):
            # Calendly puts the actionable sentence here, e.g. "start_time must be
            # in the future". Without it a 400 is indistinguishable from any other.
            parts = [
                str(item.get("message") or "").strip()
                for item in details
                if isinstance(item, dict)
            ]
            joined = "; ".join(part for part in parts if part)
            if joined and joined.lower() not in (message or "").lower():
                message = f"{message} ({joined})" if message else joined
        return title, message

    @staticmethod
    def _next_page(payload: Mapping[str, Any]) -> Optional[str]:
        pagination = payload.get("pagination") or {}
        token = pagination.get("next_page_token")
        return str(token) if token else None

    # ------------------------------------------------------------------- reads --
    async def get_current_user(self) -> Dict[str, Any]:
        """``GET /users/me`` — the authenticated user, their org and timezone."""
        payload = await self._request("GET", "/users/me")
        return payload.get("resource") or {}

    async def list_event_types(
        self,
        organization_uri: Optional[str] = None,
        user_uri: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """``GET /event_types`` — every type on the org (or the user)."""
        org = organization_uri or (self._config.organization_uri or "").strip()
        params: Dict[str, Any] = {}
        if org:
            params["organization"] = org
        elif user_uri:
            params["user"] = user_uri
        else:
            raise CalendlyValidationError(
                "CALENDLY_ORGANIZATION_URI is required to list event types",
                error_code="CALENDLY_NOT_CONFIGURED",
            )

        items: List[Dict[str, Any]] = []
        page_token: Optional[str] = None
        while True:
            if page_token:
                params["page_token"] = page_token
            payload = await self._request("GET", "/event_types", params=params)
            items.extend(payload.get("collection") or [])
            page_token = self._next_page(payload)
            if not page_token:
                return items

    async def get_event_type(self, event_type_uri: Optional[str] = None) -> Dict[str, Any]:
        """``GET /event_types/{uuid}`` — duration, location options, questions."""
        uri = (event_type_uri or (self._config.event_type_uri or "")).strip()
        if not uri:
            raise CalendlyValidationError(
                "CALENDLY_EVENT_TYPE_URI is not set", error_code="CALENDLY_NOT_CONFIGURED"
            )
        payload = await self._request("GET", uri)
        return payload.get("resource") or {}

    async def get_available_times(
        self,
        start_time: datetime,
        end_time: datetime,
        event_type_uri: Optional[str] = None,
    ) -> List[str]:
        """``GET /event_type_available_times`` — the only source of slot truth.

        Returns distinct UTC ISO-8601 instants, sorted. Calendly caps the window
        at 31 days, refuses a start in the past and offers no keyset pagination,
        so the caller pages by fortnight instead.
        """
        uri = (event_type_uri or (self._config.event_type_uri or "")).strip()
        if not uri:
            raise CalendlyValidationError(
                "CALENDLY_EVENT_TYPE_URI is not set", error_code="CALENDLY_NOT_CONFIGURED"
            )

        start = start_time if start_time.tzinfo else start_time.replace(tzinfo=timezone.utc)
        end = end_time if end_time.tzinfo else end_time.replace(tzinfo=timezone.utc)
        if end <= start:
            raise CalendlyValidationError("Availability window ends before it starts")
        if end - start > timedelta(days=MAX_AVAILABILITY_DAYS):
            raise CalendlyValidationError(
                f"Availability window may not exceed {MAX_AVAILABILITY_DAYS} days"
            )
        # Calendly refuses a start_time that is not strictly in the future, and
        # a caller asking "from today" is not a programming error - so clamp
        # forward instead of failing.
        minimum_start = datetime.now(timezone.utc) + _MIN_START_LEAD
        if start < minimum_start:
            start = minimum_start

        payload = await self._request(
            "GET",
            "/event_type_available_times",
            params={
                "event_type": uri,
                "start_time": _utc_iso(start),
                "end_time": _utc_iso(end),
            },
        )

        slots: Iterable[Mapping[str, Any]] = payload.get("collection") or []
        available = {
            str(item.get("start_time"))
            for item in slots
            if item.get("start_time")
            and str(item.get("status") or "available") == "available"
            and int(item.get("invitees_count") or 0) == 0
        }
        return sorted(available)

    async def get_scheduled_event(self, event_uri: str) -> Dict[str, Any]:
        """``GET /scheduled_events/{uuid}`` — canonical end time and join URL."""
        if not event_uri:
            raise CalendlyValidationError("A scheduled event URI is required")
        payload = await self._request("GET", event_uri)
        return payload.get("resource") or {}

    async def list_scheduled_events(
        self,
        *,
        organization_uri: Optional[str] = None,
        status: Optional[str] = None,
        min_start_time: Optional[datetime] = None,
        max_start_time: Optional[datetime] = None,
        sort: str = "start_time:asc",
        count: int = 100,
        page_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        """One page of ``GET /scheduled_events``.

        Returns the raw envelope (``collection`` + ``pagination``) rather than a
        flattened list: the sync sweep pages by ``next_page_token`` itself and
        needs to tell a genuinely empty window from a truncated one.
        """
        org = (organization_uri or (self._config.organization_uri or "")).strip()
        if not org:
            raise CalendlyValidationError(
                "CALENDLY_ORGANIZATION_URI is required to list scheduled events",
                error_code="CALENDLY_NOT_CONFIGURED",
            )
        params: Dict[str, Any] = {
            "organization": org,
            "sort": sort,
            "count": max(1, min(int(count), 100)),
        }
        if status:
            params["status"] = status
        if min_start_time is not None:
            params["min_start_time"] = _utc_iso(min_start_time)
        if max_start_time is not None:
            params["max_start_time"] = _utc_iso(max_start_time)
        if page_token:
            params["page_token"] = page_token
        return await self._request("GET", "/scheduled_events", params=params)

    async def list_event_invitees(
        self,
        event_uri: str,
        *,
        status: Optional[str] = None,
        email: Optional[str] = None,
        count: int = 100,
        page_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        """One page of ``GET /scheduled_events/{uuid}/invitees``.

        Returns the raw envelope so callers can follow ``next_page_token``.
        """
        if not event_uri:
            raise CalendlyValidationError("A scheduled event URI is required")
        params: Dict[str, Any] = {"count": max(1, min(int(count), 100))}
        if status:
            params["status"] = status
        if email:
            params["email"] = email
        if page_token:
            params["page_token"] = page_token
        path = f"{event_uri.rstrip('/')}/invitees"
        return await self._request("GET", path, params=params)

    async def get_invitee(self, invitee_uri: str) -> Dict[str, Any]:
        """``GET`` an invitee resource — the URI Calendly puts in payloads."""
        if not invitee_uri:
            raise CalendlyValidationError("An invitee URI is required")
        payload = await self._request("GET", invitee_uri)
        return payload.get("resource") or {}

    async def list_webhook_subscriptions(
        self,
        organization_uri: Optional[str] = None,
        *,
        scope: str = "organization",
    ) -> List[Dict[str, Any]]:
        """``GET /webhook_subscriptions`` — every subscription on the org.

        Calendly requires ``scope`` alongside ``organization``; omitting it
        answers 400 ``{"parameter": "scope", "message": "is missing"}``.
        """
        org = (organization_uri or (self._config.organization_uri or "")).strip()
        if not org:
            raise CalendlyValidationError(
                "CALENDLY_ORGANIZATION_URI is required to list webhook subscriptions",
                error_code="CALENDLY_NOT_CONFIGURED",
            )
        params: Dict[str, Any] = {"organization": org, "scope": scope}
        items: List[Dict[str, Any]] = []
        page_token: Optional[str] = None
        while True:
            if page_token:
                params["page_token"] = page_token
            payload = await self._request("GET", "/webhook_subscriptions", params=params)
            items.extend(payload.get("collection") or [])
            page_token = self._next_page(payload)
            if not page_token:
                return items

    async def get_webhook_subscription(self, subscription_uri: str) -> Dict[str, Any]:
        """``GET /webhook_subscriptions/{uuid}``."""
        if not subscription_uri:
            raise CalendlyValidationError("A webhook subscription URI is required")
        payload = await self._request("GET", subscription_uri)
        return payload.get("resource") or {}

    # ------------------------------------------------------------------ writes --
    async def create_invitee(
        self,
        *,
        start_time: str,
        email: str,
        timezone_name: Optional[str] = None,
        name: Optional[str] = None,
        location: Optional[Mapping[str, Any]] = None,
        event_type_uri: Optional[str] = None,
    ) -> Dict[str, Any]:
        """``POST /invitees`` — books the meeting with no redirect or iframe.

        ``start_time`` must be one of the instants ``get_available_times``
        returned; Calendly is not lenient about it. ``location`` is omitted
        entirely when it is ``None`` so the event type's default applies.
        """
        uri = (event_type_uri or (self._config.event_type_uri or "")).strip()
        if not uri:
            raise CalendlyValidationError(
                "CALENDLY_EVENT_TYPE_URI is not set", error_code="CALENDLY_NOT_CONFIGURED"
            )

        invitee: Dict[str, Any] = {
            "email": email,
            "timezone": timezone_name or self._config.timezone,
        }
        if name:
            invitee["name"] = name

        body: Dict[str, Any] = {
            "event_type": uri,
            "start_time": start_time,
            "invitee": invitee,
        }
        if location:
            body["location"] = dict(location)

        payload = await self._request("POST", "/invitees", json=body)
        return payload.get("resource") or {}

    async def cancel_scheduled_event(
        self,
        event_uri: str,
        *,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """``POST /scheduled_events/{uuid}/cancellation``.

        Calendly has no reschedule endpoint: staff either cancel here and send
        the invitee the reschedule link, or the invitee reschedules themselves.
        A 403 carries Calendly's reason ("Event in the past", "Event is
        already canceled") in the message, which callers inspect.
        """
        if not event_uri:
            raise CalendlyValidationError("A scheduled event URI is required")
        body: Dict[str, Any] = {}
        cleaned = (reason or "").strip()
        if cleaned:
            body["reason"] = cleaned
        path = f"{event_uri.rstrip('/')}/cancellation"
        payload = await self._request("POST", path, json=body)
        return payload.get("resource") or {}

    async def create_webhook_subscription(
        self,
        *,
        url: str,
        events: Iterable[str],
        organization_uri: Optional[str] = None,
        signing_key: Optional[str] = None,
        scope: str = "organization",
    ) -> Dict[str, Any]:
        """``POST /webhook_subscriptions`` — register the callback once.

        ``signing_key`` is write-only: Calendly never returns it, so the value
        we send here must already be stored in ``CALENDLY_WEBHOOK_SIGNING_KEY``
        for signature verification to match.
        """
        org = (organization_uri or (self._config.organization_uri or "")).strip()
        if not org:
            raise CalendlyValidationError(
                "CALENDLY_ORGANIZATION_URI is required to create a webhook subscription",
                error_code="CALENDLY_NOT_CONFIGURED",
            )
        key = (signing_key or (self._config.webhook_signing_key or "")).strip()
        if not key:
            raise CalendlyValidationError(
                "CALENDLY_WEBHOOK_SIGNING_KEY is not set",
                error_code="CALENDLY_NOT_CONFIGURED",
            )
        body: Dict[str, Any] = {
            "url": url,
            "events": list(events),
            "organization": org,
            "scope": scope,
            "signing_key": key,
        }
        payload = await self._request("POST", "/webhook_subscriptions", json=body)
        return payload.get("resource") or {}

    async def delete_webhook_subscription(self, subscription_uri: str) -> None:
        """``DELETE /webhook_subscriptions/{uuid}`` — stop future deliveries."""
        if not subscription_uri:
            raise CalendlyValidationError("A webhook subscription URI is required")
        await self._request("DELETE", subscription_uri)

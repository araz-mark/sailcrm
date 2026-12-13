"""Public form intake route.

The only endpoint on this API that needs no bearer token: it is called by a
browser on the marketing site. Everything that makes that acceptable lives
outside this module — the CSRF allowlist entry, the strict rate limit, the CORS
origin list and the honeypot — so the handler stays thin.
"""

from typing import Optional

from fastapi import APIRouter, Request
from fastapi import status as http_status
from fastapi.responses import Response

from backend.libs.common.logging import get_logger
from backend.services.forms.src.api.schemas import (
    LeadIntakeResponse,
    NewsletterSignupResponse,
)
from backend.services.forms.src.domain.schemas import (
    LeadIntakeRequest,
    NewsletterSignupRequest,
)
from backend.services.forms.src.services.newsletter_service import (
    get_newsletter_service,
)
from backend.services.forms.src.services.submission_service import (
    get_submission_service,
)

logger = get_logger(__name__)

public_router = APIRouter(
    prefix="/api/v1/public", tags=["Public"], redirect_slashes=False
)


def _client_ip(request: Request) -> Optional[str]:
    """Best-effort caller address, proxy-aware.

    Behind Cloudflare / Railway the socket peer is the proxy, so the
    platform's own header is read first. The raw address is never stored: the
    service keeps a salted hash for abuse-spotting and resolves the city from
    the same value (``libs/integrations/geoip``).
    """
    for header in ("cf-connecting-ip", "x-forwarded-for"):
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()
    return request.client.host if request.client else None


@public_router.post(
    "/leads",
    response_model=LeadIntakeResponse,
    status_code=http_status.HTTP_201_CREATED,
    summary="Submit a website enquiry",
)
async def create_lead(
    payload: LeadIntakeRequest,
    request: Request,
    response: Response,
) -> LeadIntakeResponse:
    """Store an enquiry and open its lead.

    A retried POST answers ``200`` with the original record instead of ``201``:
    nothing new was created, and the visitor must still see success.
    """
    result = await get_submission_service().create_submission(
        payload,
        client_ip=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
        # The whole mapping, because a proxied request answers "which city"
        # itself (CF-IPCity) and the resolver reads it before any lookup.
        request_headers=request.headers,
    )
    if result["duplicate"]:
        response.status_code = http_status.HTTP_200_OK
    return LeadIntakeResponse(**result)


@public_router.post(
    "/newsletter",
    response_model=NewsletterSignupResponse,
    status_code=http_status.HTTP_201_CREATED,
    summary="Subscribe to the newsletter from the site footer",
)
async def subscribe_newsletter(
    payload: NewsletterSignupRequest,
    request: Request,
    response: Response,
) -> NewsletterSignupResponse:
    """Store one footer signup, or refresh the interests of that address.

    A known address answers ``200`` instead of ``201``: nothing was created,
    the previous row was updated, and the visitor still sees success.
    """
    result = await get_newsletter_service().signup(
        payload,
        client_ip=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    if result["duplicate"]:
        response.status_code = http_status.HTTP_200_OK
    return NewsletterSignupResponse(**result)

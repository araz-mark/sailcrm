"""Public tracking routes.

Two unauthenticated POSTs from the marketing site:

* ``/api/v1/public/tracking/collect`` — a batched beacon of page views and
  behavioural events.
* ``/api/v1/public/consent`` — one consent decision, including a withdrawal.

Both answer ``202`` with a small body the beacon ignores. Abuse control lives
outside this module, exactly as it does for lead intake: the CSRF allowlist
entry, the strict per-path rate limit, the CORS origin list and the trusted
host allow-list.
"""

from fastapi import APIRouter
from fastapi import status as http_status

from backend.libs.common.logging import get_logger
from backend.services.analytics.src.api.schemas import (
    ConsentRecordResponse,
    TrackingCollectResponse,
)
from backend.services.analytics.src.domain.schemas import (
    ConsentRecordRequest,
    TrackingCollectRequest,
)
from backend.services.analytics.src.services.tracking_service import (
    get_tracking_service,
)

logger = get_logger(__name__)

public_router = APIRouter(
    prefix="/api/v1/public", tags=["Public"], redirect_slashes=False
)


@public_router.post(
    "/tracking/collect",
    response_model=TrackingCollectResponse,
    status_code=http_status.HTTP_202_ACCEPTED,
    summary="Record a batch of website tracking events",
)
async def collect_tracking(payload: TrackingCollectRequest) -> TrackingCollectResponse:
    """Store one beacon batch.

    The body is a plain string of JSON from ``navigator.sendBeacon`` (sent as
    ``text/plain`` so no CORS preflight is needed); FastAPI parses it anyway.
    Nothing about the response is actionable to the caller, which is why a
    partial batch is acknowledged rather than rejected.
    """
    result = await get_tracking_service().ingest_batch(payload)
    return TrackingCollectResponse(**result)


@public_router.post(
    "/consent",
    response_model=ConsentRecordResponse,
    status_code=http_status.HTTP_202_ACCEPTED,
    summary="Record a website cookie consent decision",
)
async def record_consent(payload: ConsentRecordRequest) -> ConsentRecordResponse:
    """Append the decision to ``tracking_consent_events``.

    A rejection arrives with no visitor or session id — the row is the audit
    trail of the question being asked, not a pointer to the visitor.
    """
    result = await get_tracking_service().record_consent(payload)
    return ConsentRecordResponse(**result)

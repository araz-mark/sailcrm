import asyncio
import os
import sys
from pathlib import Path
from contextlib import asynccontextmanager
from urllib.parse import urlparse
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import Receive, Scope, Send

# Add project root to path so Python can find 'backend' as a module
# This file is at: backend/api_gateway/src/main.py
# Project root is three levels up
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../'))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from backend.libs.common.config import get_config
from backend.libs.common.logging import setup_logging, get_logger
from backend.libs.common.exceptions import (
    HUPlatformException,
    AuthenticationException,
    AuthorizationException,
    ErrorCode,
    InfrastructureException,
)
from backend.libs.db.connection import initialize_database, cleanup_database
from backend.libs.security import (
    SecurityHeadersMiddleware,
    RateLimitMiddleware,
    CSRFProtectionMiddleware,
    RequestLimitsMiddleware
)

# Initialize logging
setup_logging("api_gateway")
logger = get_logger(__name__)


_HEALTHCHECK_PATHS = frozenset({"/", "/health", "/health/"})
_RAILWAY_PROBE_HOST = "healthcheck.railway.app"

# Beacon endpoints: written by website/assets/js/track.js.
_BEACON_PATHS = frozenset(
    {
        "/api/v1/public/tracking/collect",
        "/api/v1/public/consent",
    }
)


class BeaconBodyMiddleware:
    """Read a ``text/plain`` beacon body as JSON on the tracking endpoints.

    ``navigator.sendBeacon`` can only send a CORS "simple request" without a
    preflight, which restricts the content type to text/plain, and the collector
    sends its JSON string that way on purpose. FastAPI picks its parser from the
    content type, so without this the payload reaches Pydantic as a raw string
    and every batch is answered with a 422.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope.get("method") == "POST"
            and scope.get("path") in _BEACON_PATHS
        ):
            headers = scope.get("headers") or []
            content_type = b""
            for key, value in headers:
                if key.lower() == b"content-type":
                    content_type = bytes(value)
            if content_type.split(b";")[0].strip().lower() in (b"", b"text/plain"):
                scope = dict(scope)
                scope["headers"] = [
                    (key, value)
                    for key, value in headers
                    if key.lower() != b"content-type"
                ] + [(b"content-type", b"application/json")]
        await self.app(scope, receive, send)


class TrustedHostMiddlewareAllowHealth(TrustedHostMiddleware):
    """TrustedHost that never blocks liveness probes on ``/health``.

    Railway sends ``Host: healthcheck.railway.app``, which is missing from
    local ``.env.development`` allow-lists and otherwise returns 400.
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") in _HEALTHCHECK_PATHS:
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


def _trusted_hosts_with_railway_probe(base_hosts: list[str]) -> list[str]:
    """
    Ensure the Host headers Railway sends are allowed.

    Health probes arrive with Host ``healthcheck.railway.app`` and generated
    domains use ``*.up.railway.app``; without this TrustedHostMiddleware
    answers 400 Invalid host header and the deploy looks unhealthy.
    """
    hosts = [str(h).strip() for h in base_hosts if str(h).strip()]
    seen = {h.lower() for h in hosts}

    def _add(host: str, source: str) -> None:
        value = host.strip()
        if not value or value.lower() in seen:
            return
        hosts.append(value)
        seen.add(value.lower())
        logger.info("Trusted hosts: added %s from %s", value, source)

    _add(_RAILWAY_PROBE_HOST, "railway healthcheck")
    if os.getenv("RAILWAY_ENVIRONMENT") or os.getenv("RAILWAY_PROJECT_ID"):
        _add("*.up.railway.app", "railway generated domain")
        public_domain = (os.getenv("RAILWAY_PUBLIC_DOMAIN") or "").strip()
        if public_domain:
            hostname = urlparse(
                public_domain if "://" in public_domain else f"https://{public_domain}"
            ).hostname
            _add(hostname or public_domain.split(":")[0], "RAILWAY_PUBLIC_DOMAIN")
    return hosts


async def _request_trace_middleware(request: Request, call_next):
    """
    Outermost middleware — logs every inbound HTTP request before any other
    middleware or route handler runs, so 4xx/5xx responses can be traced back
    to the exact request that produced them.
    """
    logger.info(
        "GATEWAY_INBOUND method=%s path=%s query=%s origin=%s user_agent=%s cf_ip=%s",
        request.method,
        request.url.path,
        str(request.url.query) or "-",
        request.headers.get("origin", "-"),
        (request.headers.get("user-agent") or "-")[:120],
        request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for") or request.client.host if request.client else "-",
    )
    response = await call_next(request)
    logger.info(
        "GATEWAY_OUTBOUND method=%s path=%s status=%s",
        request.method,
        request.url.path,
        response.status_code,
    )
    return response


async def _calendly_background_loop(interval_seconds: int, *, run_sweep: bool) -> None:
    """Reconcile Calendly in the background for as long as the process runs.

    ``run_sweep=True`` runs the full reconciliation (which also drains pending
    webhook rows first). Without it, only the inbox is drained so deliveries a
    crash left pending are still applied when periodic sync is turned off.
    """
    from backend.services.booking.src.services.calendly_sync_service import (
        get_calendly_sync_service,
    )

    interval = max(60, int(interval_seconds or 300))
    service = get_calendly_sync_service()
    while True:
        try:
            if run_sweep:
                result = await service.run_sync()
                logger.info(
                    "Calendly periodic sync: events=%s invitees=%s imported=%s "
                    "updated=%s cancelled=%s rescheduled=%s",
                    result.get("scanned_events"),
                    result.get("scanned_invitees"),
                    result.get("imported"),
                    result.get("updated"),
                    result.get("cancelled"),
                    result.get("rescheduled"),
                )
            else:
                await service.process_pending_webhook_events(limit=100)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("[WARN] Calendly background loop failed: %s", e)
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    # Startup
    logger.info("[START] Starting API Gateway...")
    calendly_task: asyncio.Task | None = None
    
    try:
        await initialize_database()
        logger.info("[OK] Database connection initialized")
    except Exception as e:
        # Do not block Cloud Run startup — bind :8080 and surface DB status via /health.
        logger.error(
            "[ERROR] Database init failed (gateway will start; /health reports unhealthy): %s",
            e,
        )

    # The realtime fan-out is best effort: without it the socket stays connected
    # but only carries heartbeats, and the bell falls back to polling.
    try:
        from backend.libs.realtime import start_subscriber

        await start_subscriber()
        logger.info("[OK] Realtime subscriber started")
    except Exception as e:
        logger.error("[ERROR] Realtime subscriber failed to start: %s", e)

    # Calendly reconciliation: the sweep keeps the diary aligned with meetings
    # booked directly in Calendly; without it, pending webhook deliveries are
    # still drained periodically.
    try:
        calendly_config = get_config().calendly
        if calendly_config.sync_enabled and calendly_config.is_sync_ready:
            calendly_task = asyncio.create_task(
                _calendly_background_loop(
                    calendly_config.sync_interval_seconds,
                    run_sweep=True,
                )
            )
            logger.info(
                "[OK] Calendly sync loop started (every %ss)",
                max(60, int(calendly_config.sync_interval_seconds or 300)),
            )
        elif calendly_config.is_webhook_ready:
            calendly_task = asyncio.create_task(
                _calendly_background_loop(
                    calendly_config.sync_interval_seconds,
                    run_sweep=False,
                )
            )
            logger.info("[OK] Calendly webhook inbox loop started")
    except Exception as e:
        logger.error("[ERROR] Calendly background loop failed to start: %s", e)

    yield

    logger.info("[END] Shutting down API Gateway...")
    if calendly_task is not None:
        calendly_task.cancel()
        try:
            await calendly_task
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.warning("[WARN] Calendly background loop shutdown failed: %s", e)
    try:
        from backend.libs.realtime import close_publisher, stop_subscriber

        await stop_subscriber()
        await close_publisher()
    except Exception as e:
        logger.warning("[WARN] Realtime shutdown failed: %s", e)
    try:
        from backend.libs.cache import store as cache_store

        await cache_store.close()
    except Exception as e:
        logger.warning("[WARN] Cache shutdown failed: %s", e)
    try:
        await cleanup_database(wait_for_connections=True, timeout=30.0)
        logger.info("[OK] Cleanup completed")
    except Exception as e:
        logger.error(f"[ERROR] Error during cleanup: {e}")


# Create FastAPI app
# Note: redirect_slashes=False prevents automatic redirects that break CORS
app = FastAPI(
    title="SIAL Accountants API",
    description="API for the SIAL Accountants website (CMS, forms, pricing, analytics, consent, marketing)",
    version="1.0.1",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
    redirect_slashes=False  # Disable automatic trailing slash redirects to prevent CORS issues
)

# Get configuration
config = get_config()

# Log CORS configuration for debugging
logger.info(f"CORS Origins: {config.security.cors_origins}")
logger.info(f"CORS Methods: {config.security.cors_allow_methods}")
logger.info(f"CORS Credentials: {config.security.cors_allow_credentials}")
logger.info(f"Trusted hosts (Host header): {config.security.trusted_hosts}")

# ===========================================
# SECURITY MIDDLEWARE (Order matters!)
# ===========================================
# Starlette wraps middleware so the LAST one added runs FIRST (outermost).
# Inbound order, outermost to innermost:
#   request trace -> CORS -> security headers -> error envelope ->
#   beacon body -> CSRF -> rate limit -> request limits -> trusted host -> app
#
# CORSMiddleware must wrap every middleware that can answer on its own (rate
# limit 429, request limits 413/414/431, trusted host 400, CSRF 403). A
# rejection rendered outside CORS carries no Access-Control-Allow-Origin, and
# the browser then reports "blocked by CORS policy" instead of the real 4xx.

# 1. Trusted Host — validate Host header (SECURITY_TRUSTED_HOSTS; see env.template)
# Also auto-allow the hostnames Railway uses for health probes and domains.
_allowed_hosts = _trusted_hosts_with_railway_probe(list(config.security.trusted_hosts))
logger.info("Trusted hosts (effective): %s", _allowed_hosts)
app.add_middleware(
    TrustedHostMiddlewareAllowHealth,
    allowed_hosts=_allowed_hosts,
)

# 2. Request Limits - Prevent DoS attacks by limiting request size
app.add_middleware(RequestLimitsMiddleware)

# 3. Rate Limiting - Protect against brute force and API abuse
# Stricter limits for the credential endpoints; every other route uses the
# global limit from SecurityConfig. Development triples the allowance.
_dev = config.is_development()
_login_limit = config.security.auth_login_limit * (3 if _dev else 1)
_refresh_limit = config.security.auth_refresh_limit * (2 if _dev else 1)
# The public intake is a single write-only endpoint that the whole marketing
# site posts to, so it gets its own budget: 10 enquiries per minute per IP is
# far above any human, and low enough to blunt a scripted flood. Strict paths
# are matched exactly, so this is the literal path and not a prefix.
_intake_limit = 10 * (3 if _dev else 1)
# Tracking is the highest-volume public surface: one beacon batch per page plus
# consent writes. 120/min still allows a scripted abuse ceiling, but a real
# visitor cannot come close. Consent changes are rare, so they get a tighter
# budget of their own. Strict paths are matched exactly (see rate_limit.py).
_collect_limit = 120 * (3 if _dev else 1)
_consent_limit = 10 * (3 if _dev else 1)
# The footer newsletter is on every page, so a curious visitor may submit it a
# few times while editing the address; 6/min still blocks a scripted flood.
_newsletter_limit = 6 * (3 if _dev else 1)
# Booking wizard. Availability is a read of the Calendly calendar, so it is the
# most frequently called of the four; drafts autosave on every step and on
# blurred fields; one draft read per resume. Confirm is deliberately the
# tightest limit in the gateway because each accepted call creates a calendar
# event — reCAPTCHA is the second gate, not the first.
_booking_availability_limit = 60 * (3 if _dev else 1)
_booking_draft_limit = 30 * (3 if _dev else 1)
_booking_draft_read_limit = 60 * (3 if _dev else 1)
_booking_confirm_limit = 5
# Calendly webhooks: the HMAC signature is the gate, the limit only blunts a
# flood of unsigned junk. Bursts of deliveries (a reschedule sweep) stay under it.
_calendly_webhook_limit = 300 * (3 if _dev else 1)

auth_limits = {
    "/api/v1/auth/login": (_login_limit, 60),
    "/api/v1/auth/change-password": (_login_limit, 60),
    "/api/v1/auth/refresh": (_refresh_limit, 60),
    "/api/v1/public/leads": (_intake_limit, 60),
    "/api/v1/public/newsletter": (_newsletter_limit, 60),
    "/api/v1/public/tracking/collect": (_collect_limit, 60),
    "/api/v1/public/consent": (_consent_limit, 60),
    "/api/v1/public/booking/availability": (_booking_availability_limit, 60),
    "/api/v1/public/booking/drafts": (_booking_draft_limit, 60),
    "/api/v1/public/booking/draft": (_booking_draft_read_limit, 60),
    "/api/v1/public/booking/confirm": (_booking_confirm_limit, 60),
    "/api/v1/webhooks/calendly": (_calendly_webhook_limit, 60),
}

app.add_middleware(
    RateLimitMiddleware,
    strict_paths=auth_limits
)

# 4. CSRF Protection - Protect against cross-site request forgery
# Note: For JWT-based auth, CSRF is less critical but still recommended
app.add_middleware(CSRFProtectionMiddleware, enable_csrf=config.security.enable_csrf)

# 5. Beacon Body — let the tracking endpoints accept the un-preflighted
# text/plain body that navigator.sendBeacon is limited to (see track.js).
app.add_middleware(BeaconBodyMiddleware)

# 6. Error envelope - a crash must answer INSIDE the CORS layer. Middleware
# added later wraps earlier ones, so this sits under CORSMiddleware deliberately;
# it is registered after the security middlewares above so a crash in any of
# them is also converted into the JSON envelope. An unhandled exception that
# escapes to ServerErrorMiddleware comes back with no Access-Control-Allow-Origin,
# and the browser then reports a CORS failure, hiding the real 500.
async def _error_envelope_middleware(request: Request, call_next):
    try:
        return await call_next(request)
    except Exception as exc:  # noqa: BLE001 - last-resort guard, logged below
        logger.error(
            "Unhandled error on %s %s: %s",
            request.method,
            request.url.path,
            exc,
            exc_info=True,
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": "Internal server error",
                "error_code": "1000",
                "message": "An unexpected error occurred",
            },
        )


app.middleware("http")(_error_envelope_middleware)

# 7. Security Headers - Add security headers to all responses
app.add_middleware(SecurityHeadersMiddleware)

# 8. CORS - Configure cross-origin resource sharing
# Registered after the middlewares that can short-circuit a request so every
# response — including 429/413/431/400 rejections and crash envelopes — is
# decorated with Access-Control-Allow-Origin before it leaves the app.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.security.cors_origins,
    allow_credentials=config.security.cors_allow_credentials,
    allow_methods=config.security.cors_allow_methods,
    allow_headers=config.security.cors_allow_headers,
)

# 9. Request Trace — MUST be added last so it wraps all other middleware
# and therefore executes first on every inbound request.
app.middleware("http")(_request_trace_middleware)


@app.exception_handler(HUPlatformException)
async def platform_exception_handler(request: Request, exc: HUPlatformException):
    """Handle platform-specific exceptions."""
    logger.error(f"Platform exception: {exc.message}", extra=exc.to_dict())
    
    # Return appropriate status code based on exception type
    status_code = 400  # Default
    
    # Authentication exceptions should return 401
    if isinstance(exc, AuthenticationException):
        status_code = 401
    # Authorization exceptions should return 403
    elif isinstance(exc, AuthorizationException):
        status_code = 403
    # Database/config failures are server-side, not the caller's fault
    elif isinstance(exc, InfrastructureException):
        status_code = 500

    # Business outcomes override the type-based default so the client can react
    if exc.error_code == ErrorCode.RESOURCE_NOT_FOUND:
        status_code = 404
    elif exc.error_code == ErrorCode.RESOURCE_ALREADY_EXISTS:
        status_code = 409

    # An exception may carry its own status (booking: 409 lost slot, 502
    # uncertain Calendly write, 503 unavailable calendar) and headers (the
    # Retry-After that tells the wizard when to ask again).
    if getattr(exc, "http_status", None):
        status_code = exc.http_status
    
    response = JSONResponse(
        status_code=status_code,
        content=exc.to_dict(),
        headers=getattr(exc, "headers", None) or None,
    )
    
    # CORS middleware should handle this, but ensure headers are set
    # The CORS middleware will add headers automatically
    return response


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    """Handle general exceptions."""
    logger.error(f"Unexpected error: {str(exc)}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "error_code": "1000",
            "message": "An unexpected error occurred"
        }
    )


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "SIAL Accountants API",
        "version": "1.0.1",
        "status": "healthy"
    }


@app.get("/api/v1/pool-stats")
async def pool_statistics():
    """Get database connection pool statistics for monitoring."""
    try:
        from backend.libs.db.connection import get_pool_statistics
        stats = await get_pool_statistics()
        return {
            "status": "success",
            "pool": stats
        }
    except Exception as e:
        logger.error(f"Failed to get pool statistics: {e}")
        return {
            "status": "error",
            "error": str(e)
        }


@app.get("/api/v1/status")
async def api_status():
    """API status endpoint."""
    return {
        "api_version": "v1",
        "status": "operational",
        "services": {
            "users": "operational",
            "forms": "operational",
            "analytics": "operational",
        }
    }


# ===========================================
# ROUTER REGISTRATION
# ===========================================
# Only the domains required by the SIAL Accountants website are mounted here.
# Each domain service owns its prefix; the gateway re-exports the router so the
# routes run in-process (one deployable, no premature microservices).
#
# Legacy Hajj & Umrah / solar-CRM routers (analytics, branches, channels,
# chatbot_proxy, chatbot_testing, contacts, documents, facebook_leads, inbox,
# notes, platform, products, realtime, settings, whatsapp, whatsapp_proxy) were
# moved to backend/_archive/legacy_hajj_umrah_solar/ and are no longer imported.

from backend.api_gateway.src.routes.health import router as health_router
from backend.api_gateway.src.routes.auth import router as auth_router
from backend.api_gateway.src.routes.users import router as users_router
from backend.api_gateway.src.routes.forms import router as forms_router
from backend.api_gateway.src.routes.lead_stages import router as lead_stages_router
from backend.api_gateway.src.routes.lead_sources import router as lead_sources_router
from backend.api_gateway.src.routes.public_leads import router as public_leads_router
from backend.api_gateway.src.routes.tracking import router as tracking_router
from backend.api_gateway.src.routes.booking import router as booking_router
from backend.api_gateway.src.routes.public_booking import router as public_booking_router
from backend.api_gateway.src.routes.calendly_webhook import router as calendly_webhook_router
from backend.api_gateway.src.routes.dashboard import router as dashboard_router
from backend.api_gateway.src.routes.notifications import router as notifications_router
from backend.api_gateway.src.routes.realtime import router as realtime_router

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(forms_router)
app.include_router(lead_stages_router)
app.include_router(lead_sources_router)
app.include_router(public_leads_router)
app.include_router(tracking_router)
app.include_router(booking_router)
app.include_router(public_booking_router)
app.include_router(calendly_webhook_router)
app.include_router(dashboard_router)
app.include_router(notifications_router)
app.include_router(realtime_router)

logger.info(
    "Mounted routers: health, auth, users, forms, lead_stages, lead_sources, "
    "public_leads, tracking, booking, public_booking, calendly_webhook, "
    "dashboard, notifications, realtime"
)


# ===========================================
# MEDIA FILES SERVING (Development Only)
# ===========================================
# Mount media files for local development
# In production, files should be served via CDN or external storage
if config.media.serve_files and config.media.storage_backend == "local":
    media_root_path = Path(config.media.media_root)
    
    # Resolve absolute path
    if not media_root_path.is_absolute():
        # If relative path, resolve from project root
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../'))
        media_root_path = Path(project_root) / media_root_path
    
    # Ensure media directory exists
    media_root_path.mkdir(parents=True, exist_ok=True)
    
    # Mount static files
    try:
        app.mount(
            config.media.media_url,
            StaticFiles(directory=str(media_root_path)),
            name="media"
        )
        logger.info(f"[OK] Media files mounted at {config.media.media_url} from {media_root_path}")
    except Exception as e:
        logger.warning(f"[WARN] Failed to mount media files: {e}")
        logger.warning("[WARN] Media files will not be served via API Gateway")
else:
    if config.media.storage_backend != "local":
        logger.info(f"[INFO] Media storage backend is '{config.media.storage_backend}' - files will be served via external storage")
    else:
        logger.info("[INFO] Media file serving is disabled - files should be served via CDN or external storage")


if __name__ == "__main__":
    import uvicorn
    
    # Get configuration
    config = get_config()
    
    # Run the server
    uvicorn.run(
        "main:app",
        host=config.microservice.service_host,
        port=config.microservice.service_port,
        reload=config.is_development(),
        log_level=config.observability.log_level.lower()
    )

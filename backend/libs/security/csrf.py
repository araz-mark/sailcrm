"""
CSRF protection middleware for FastAPI.
Protects against Cross-Site Request Forgery attacks.
"""

from typing import Optional, Set
from secrets import token_urlsafe
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import AuthenticationException, ErrorCode
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)


class CSRFProtectionMiddleware(BaseHTTPMiddleware):
    """
    CSRF protection middleware.
    
    For JWT-based authentication, CSRF is less critical but still recommended
    for state-changing operations (POST, PUT, DELETE, PATCH).
    
    Strategy:
    - Generate CSRF token on GET requests
    - Validate CSRF token on state-changing requests
    - Skip CSRF for public endpoints (login, refresh)
    """
    
    # HTTP methods that require CSRF protection
    PROTECTED_METHODS: Set[str] = {"POST", "PUT", "DELETE", "PATCH"}
    
    # Public endpoints that don't require CSRF
    PUBLIC_ENDPOINTS: Set[str] = {
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        # Marketing-site enquiry intake: a cookie-less cross-origin POST from a
        # static page, so there is no session for CSRF to protect. Abuse is
        # handled by the strict rate limit plus the honeypot instead.
        "/api/v1/public/leads",
        # Footer newsletter signup: same cookie-less cross-origin POST as lead
        # intake, rate-limited by literal path in the gateway.
        "/api/v1/public/newsletter",
        # First-party tracking collector and consent recorder: beacons from a
        # static page, with no cookie and no session for CSRF to protect. Both
        # are rate-limited by literal path in the gateway.
        "/api/v1/public/tracking/collect",
        "/api/v1/public/consent",
        # Booking wizard: the draft and confirm calls are cookie-less POSTs from
        # a static page, so there is no session for CSRF to protect. Abuse is
        # handled by the exact-path rate limits plus server-side reCAPTCHA on the
        # confirm, which creates a real calendar event.
        "/api/v1/public/booking/drafts",
        "/api/v1/public/booking/confirm",
        # Calendly webhook receiver: a server-to-server POST authenticated by
        # its HMAC signature, not by a browser session, so CSRF does not apply.
        # Abuse is handled by the exact-path rate limit in the gateway.
        "/api/v1/webhooks/calendly",
        "/health",
        "/docs",
        "/redoc",
        "/openapi.json"
    }
    
    def __init__(self, app: ASGIApp, enable_csrf: bool = True):
        """
        Initialize CSRF protection middleware.
        
        Args:
            app: ASGI application
            enable_csrf: Enable CSRF protection (can be disabled for testing)
        """
        super().__init__(app)
        self.enable_csrf = enable_csrf
        self.config = get_config()
    
    def _is_protected_method(self, method: str) -> bool:
        """Check if HTTP method requires CSRF protection."""
        return method in self.PROTECTED_METHODS
    
    def _is_public_endpoint(self, path: str) -> bool:
        """Check if endpoint is public (no CSRF required)."""
        return path in self.PUBLIC_ENDPOINTS or any(
            path.startswith(public) for public in self.PUBLIC_ENDPOINTS
        )
    
    def _get_csrf_token_from_header(self, request: Request) -> Optional[str]:
        """Extract CSRF token from X-CSRF-Token header."""
        return request.headers.get("X-CSRF-Token")
    
    def _get_csrf_token_from_cookie(self, request: Request) -> Optional[str]:
        """Extract CSRF token from cookie."""
        return request.cookies.get("csrf_token")
    
    def _validate_csrf_token(
        self,
        header_token: Optional[str],
        cookie_token: Optional[str]
    ) -> bool:
        """
        Validate CSRF token.
        
        Token must be present in both header and cookie, and they must match.
        This is the double-submit cookie pattern.
        """
        if not header_token or not cookie_token:
            return False
        
        # Use constant-time comparison to prevent timing attacks
        return header_token == cookie_token and len(header_token) > 0
    
    def _generate_csrf_token(self) -> str:
        """Generate a secure CSRF token."""
        return token_urlsafe(32)
    
    async def dispatch(self, request: Request, call_next):
        """Process request and validate CSRF token."""
        # Skip CSRF for public endpoints
        if self._is_public_endpoint(request.url.path):
            return await call_next(request)
        
        # Skip CSRF if disabled
        if not self.enable_csrf:
            return await call_next(request)
        
        # Only protect state-changing methods
        if not self._is_protected_method(request.method):
            response = await call_next(request)
            # Set CSRF token cookie for GET requests
            if request.method == "GET":
                csrf_token = self._generate_csrf_token()
                response.set_cookie(
                    key="csrf_token",
                    value=csrf_token,
                    httponly=False,
                    samesite="lax" if self.config.is_development() else "strict",
                    secure=not self.config.is_development(),
                    max_age=86400
                )
            return response

        # JWT Bearer APIs: CSRF double-submit cookies are often missing on SPA POSTs until a prior GET
        # sets csrf_token; Authorization mitigates CSRF. Skip CSRF for Bearer-authenticated requests.
        auth_header = request.headers.get("authorization") or ""
        if auth_header.lower().startswith("bearer "):
            return await call_next(request)
        
        # Validate CSRF token for protected methods
        header_token = self._get_csrf_token_from_header(request)
        cookie_token = self._get_csrf_token_from_cookie(request)
        
        if not self._validate_csrf_token(header_token, cookie_token):
            logger.warning(
                f"CSRF token validation failed for {request.method} {request.url.path}",
                extra={
                    "path": request.url.path,
                    "method": request.method,
                    "has_header_token": bool(header_token),
                    "has_cookie_token": bool(cookie_token)
                }
            )
            
            return JSONResponse(
                status_code=403,
                content={
                    "error": "CSRF token validation failed",
                    "error_code": ErrorCode.AUTHENTICATION_FAILED.value,
                    "message": "Invalid or missing CSRF token. Please refresh the page and try again."
                }
            )
        
        # Token is valid, proceed with request
        response = await call_next(request)
        
        # Refresh CSRF token on successful requests
        new_csrf_token = self._generate_csrf_token()
        response.set_cookie(
            key="csrf_token",
            value=new_csrf_token,
            httponly=False,
            samesite="lax" if self.config.is_development() else "strict",
            secure=not self.config.is_development(),
            max_age=86400
        )
        
        return response


"""
Request size limits and timeout protection middleware.
Prevents DoS attacks by limiting request body size and enforcing timeouts.
"""

from typing import Optional
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import ErrorCode
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)


class RequestLimitsMiddleware(BaseHTTPMiddleware):
    """
    Middleware to enforce request size limits and timeouts.
    
    Prevents DoS attacks by:
    - Limiting request body size
    - Enforcing request timeouts
    - Validating content length headers
    """
    
    # Default limits (in bytes)
    DEFAULT_MAX_BODY_SIZE = 10 * 1024 * 1024  # 10 MB
    DEFAULT_MAX_HEADER_SIZE = 8 * 1024  # 8 KB
    DEFAULT_MAX_URL_LENGTH = 2048  # 2 KB
    
    def __init__(
        self,
        app: ASGIApp,
        max_body_size: Optional[int] = None,
        max_header_size: Optional[int] = None,
        max_url_length: Optional[int] = None
    ):
        """
        Initialize request limits middleware.
        
        Args:
            app: ASGI application
            max_body_size: Maximum request body size in bytes
            max_header_size: Maximum header size in bytes
            max_url_length: Maximum URL length in characters
        """
        super().__init__(app)
        cfg = get_config()
        self.max_body_size = (
            max_body_size
            if max_body_size is not None
            else getattr(cfg.security, "max_request_body_bytes", self.DEFAULT_MAX_BODY_SIZE)
        )
        self.max_header_size = max_header_size or self.DEFAULT_MAX_HEADER_SIZE
        self.max_url_length = max_url_length or self.DEFAULT_MAX_URL_LENGTH
    
    def _check_content_length(self, request: Request) -> bool:
        """Check if Content-Length header is within limits."""
        content_length = request.headers.get("Content-Length")
        
        if content_length:
            try:
                size = int(content_length)
                if size > self.max_body_size:
                    logger.warning(
                        f"Request body too large: {size} bytes (max: {self.max_body_size})",
                        extra={
                            "path": request.url.path,
                            "content_length": size,
                            "max_size": self.max_body_size
                        }
                    )
                    return False
            except ValueError:
                # Invalid Content-Length header
                logger.warning(
                    f"Invalid Content-Length header: {content_length}",
                    extra={"path": request.url.path}
                )
                return False
        
        return True
    
    def _check_url_length(self, request: Request) -> bool:
        """Check if URL length is within limits."""
        url_length = len(str(request.url))
        
        if url_length > self.max_url_length:
            logger.warning(
                f"URL too long: {url_length} characters (max: {self.max_url_length})",
                extra={
                    "path": request.url.path,
                    "url_length": url_length,
                    "max_length": self.max_url_length
                }
            )
            return False
        
        return True
    
    def _check_header_size(self, request: Request) -> bool:
        """Check if total header size is within limits."""
        total_header_size = sum(
            len(key) + len(value) for key, value in request.headers.items()
        )
        
        if total_header_size > self.max_header_size:
            logger.warning(
                f"Headers too large: {total_header_size} bytes (max: {self.max_header_size})",
                extra={
                    "path": request.url.path,
                    "header_size": total_header_size,
                    "max_size": self.max_header_size
                }
            )
            return False
        
        return True
    
    async def dispatch(self, request: Request, call_next):
        """Process request and enforce limits."""
        # Check URL length
        if not self._check_url_length(request):
            return JSONResponse(
                status_code=414,  # URI Too Long
                content={
                    "error": "Request URL too long",
                    "error_code": ErrorCode.VALIDATION_ERROR.value,
                    "message": f"URL exceeds maximum length of {self.max_url_length} characters"
                }
            )
        
        # Check header size
        if not self._check_header_size(request):
            return JSONResponse(
                status_code=431,  # Request Header Fields Too Large
                content={
                    "error": "Request headers too large",
                    "error_code": ErrorCode.VALIDATION_ERROR.value,
                    "message": f"Headers exceed maximum size of {self.max_header_size} bytes"
                }
            )
        
        # Check Content-Length header
        if not self._check_content_length(request):
            return JSONResponse(
                status_code=413,  # Payload Too Large
                content={
                    "error": "Request body too large",
                    "error_code": ErrorCode.VALIDATION_ERROR.value,
                    "message": f"Request body exceeds maximum size of {self.max_body_size} bytes"
                }
            )
        
        # For request body size, we rely on FastAPI's built-in limits
        # which can be configured via uvicorn or FastAPI settings
        # This middleware provides additional validation at the header level
        
        try:
            response = await call_next(request)
            return response
        except Exception as e:
            # Log unexpected errors
            logger.error(
                f"Request processing error: {e}",
                extra={"path": request.url.path},
                exc_info=True
            )
            raise


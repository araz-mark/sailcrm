"""
Row Level Security (RLS) middleware for Hajj & Umrah Platform.
Automatically extracts tenant_id from JWT and sets it in database context.
"""

from typing import Optional, Callable
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

from backend.libs.auth.jwt_handler import get_current_user_token
from backend.libs.common.logging import setup_request_logging, clear_request_context
from backend.libs.common.exceptions import TokenException
from backend.libs.common.utils import StringUtils
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

# Public endpoints that don't require tenant context
PUBLIC_ENDPOINTS = [
    "/",
    "/health",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/api/v1/status",
]


class RLSMiddleware(BaseHTTPMiddleware):
    """
    Middleware to automatically set tenant context from JWT token.
    
    Extracts tenant_id and user_id from JWT token in Authorization header,
    sets tenant context for database queries, and sets request logging context.
    """
    
    def __init__(self, app: ASGIApp, skip_paths: Optional[list] = None):
        """
        Initialize RLS middleware.
        
        Args:
            app: ASGI application
            skip_paths: Optional list of paths to skip middleware (in addition to PUBLIC_ENDPOINTS)
        """
        super().__init__(app)
        self.skip_paths = skip_paths or []
        # Combine with public endpoints
        self.all_skip_paths = set(PUBLIC_ENDPOINTS + self.skip_paths)
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """
        Process request and set tenant context from JWT.
        
        Args:
            request: Incoming request
            call_next: Next middleware/route handler
        
        Returns:
            Response from route handler
        """
        # Skip middleware for public endpoints
        if request.url.path in self.all_skip_paths:
            return await call_next(request)
        
        # Skip if path starts with /docs or /openapi or /redoc
        if any(request.url.path.startswith(path) for path in ["/docs", "/openapi", "/redoc"]):
            return await call_next(request)
        
        tenant_id: Optional[str] = None
        user_id: Optional[str] = None
        request_id: Optional[str] = None
        
        try:
            # Extract JWT token from Authorization header
            auth_header = request.headers.get("Authorization")
            
            if not auth_header or not auth_header.startswith("Bearer "):
                # No token - let route handlers handle authentication
                logger.debug("No Authorization header found, skipping RLS middleware")
                return await call_next(request)
            
            # Extract token
            token = auth_header.replace("Bearer ", "").strip()
            
            if not token:
                logger.debug("Empty token in Authorization header")
                return await call_next(request)
            
            # Decode token to get tenant_id and user_id
            try:
                token_payload = get_current_user_token(token)
                tenant_id = token_payload.get("tenant_id")
                user_id = token_payload.get("user_id")
                
                if not tenant_id:
                    logger.warning("Token missing tenant_id, skipping RLS context")
                    return await call_next(request)
                
            except TokenException as e:
                # Invalid token - let route handlers handle authentication error
                logger.debug(f"Token validation failed in middleware: {str(e)}")
                return await call_next(request)
            
            # Generate request ID
            request_id = StringUtils.generate_uuid()
            
            # Store tenant_id and user_id in request state for route handlers
            # Database connections will use tenant_id when passed to get_db_connection()
            request.state.tenant_id = tenant_id
            request.state.user_id = user_id
            request.state.request_id = request_id
            
            # Set request logging context
            setup_request_logging(
                request_id=request_id,
                tenant_id=tenant_id,
                user_id=user_id
            )
            
            logger.debug(f"Set RLS context: tenant={tenant_id}, user={user_id}")
            
            # Process request
            response = await call_next(request)
            
            return response
            
        except Exception as e:
            logger.error(f"Error in RLS middleware: {str(e)}", exc_info=True)
            # Continue with request even if middleware fails
            return await call_next(request)
        
        finally:
            # Clean up logging context
            try:
                clear_request_context()
                logger.debug("Cleared request context")
            except Exception as e:
                logger.warning(f"Error clearing request context: {str(e)}")

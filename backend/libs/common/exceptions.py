"""
Typed exceptions for the SIAL Accountants API.

Services raise these; the gateway's handlers turn them into the HTTP envelope
{error, error_code, details}. Routers never build ad-hoc HTTP errors for
domain cases.
"""

from typing import Optional, Dict, Any
from enum import Enum


class ErrorCode(str, Enum):
    """Standardized error codes for the platform."""
    
    # System Errors (1000-1999)
    INTERNAL_ERROR = "1000"
    CONFIGURATION_ERROR = "1001"
    DATABASE_ERROR = "1002"
    EXTERNAL_SERVICE_ERROR = "1003"
    
    # Authentication & Authorization (2000-2999)
    AUTHENTICATION_FAILED = "2000"
    AUTHORIZATION_DENIED = "2001"
    TOKEN_EXPIRED = "2002"
    TOKEN_INVALID = "2003"
    INSUFFICIENT_PERMISSIONS = "2004"
    
    # Validation (4000-4999)
    VALIDATION_ERROR = "4000"
    REQUIRED_FIELD_MISSING = "4001"
    INVALID_FORMAT = "4002"
    INVALID_VALUE = "4003"
    
    # Business Logic (5000-5999)
    BUSINESS_RULE_VIOLATION = "5000"
    RESOURCE_NOT_FOUND = "5001"
    RESOURCE_ALREADY_EXISTS = "5002"
    OPERATION_NOT_ALLOWED = "5003"
    
    # Rate Limiting (7000-7999)
    RATE_LIMIT_EXCEEDED = "7000"
    QUOTA_EXCEEDED = "7001"

    # Booking (named, not numbered). The wizard branches on these: a lost slot
    # sends the visitor back to the availability step, an uncertain outcome
    # shows the reference and the phone number instead of a retry button, and
    # an unavailable calendar hides the step entirely. A number would force the
    # browser to keep its own copy of the mapping.
    CALENDAR_UNAVAILABLE = "CALENDAR_UNAVAILABLE"
    SLOT_UNAVAILABLE = "SLOT_UNAVAILABLE"
    BOOKING_UNCERTAIN = "BOOKING_UNCERTAIN"
    BOOKING_UNAVAILABLE = "BOOKING_UNAVAILABLE"
    BOOKING_ALREADY_CONFIRMED = "BOOKING_ALREADY_CONFIRMED"
    BOOKING_IN_PROGRESS = "BOOKING_IN_PROGRESS"
    DRAFT_NOT_FOUND = "DRAFT_NOT_FOUND"
    DRAFT_EXPIRED = "DRAFT_EXPIRED"
    RECAPTCHA_REJECTED = "RECAPTCHA_REJECTED"


class HUPlatformException(Exception):
    """Base exception for all platform exceptions."""
    
    def __init__(
        self,
        message: str,
        error_code: Optional[ErrorCode] = None,
        details: Optional[Dict[str, Any]] = None,
        http_status: Optional[int] = None,
        headers: Optional[Dict[str, str]] = None,
    ):
        self.message = message
        self.error_code = error_code or ErrorCode.INTERNAL_ERROR
        self.details = details or {}
        # A few outcomes need a status the type alone cannot express (502 for an
        # uncertain Calendly write, 503 with Retry-After for a calendar we could
        # not read). The gateway's handler honours both when present.
        self.http_status = http_status
        self.headers = headers or {}
        super().__init__(self.message)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert exception to dictionary for API responses."""
        return {
            "error": self.message,
            "error_code": self.error_code.value,
            "details": self.details,
        }


# ===========================================
# SYSTEM EXCEPTIONS
# ===========================================

class InfrastructureException(HUPlatformException):
    """Infrastructure and system-level exceptions."""
    pass


class DatabaseException(InfrastructureException):
    """Database-related exceptions."""
    
    def __init__(self, message: str, query: Optional[str] = None, **kwargs):
        # Pass error_code as keyword argument to avoid conflict
        kwargs.pop('error_code', None)  # Remove if present to avoid duplicate
        super().__init__(message, error_code=ErrorCode.DATABASE_ERROR, **kwargs)
        self.query = query


class ExternalAPIException(InfrastructureException):
    """External API integration exceptions."""
    
    def __init__(self, message: str, service: Optional[str] = None, **kwargs):
        super().__init__(message, ErrorCode.EXTERNAL_SERVICE_ERROR, **kwargs)
        self.service = service


class ConfigurationException(InfrastructureException):
    """Configuration-related exceptions."""
    
    def __init__(self, message: str, config_key: Optional[str] = None, **kwargs):
        super().__init__(message, ErrorCode.CONFIGURATION_ERROR, **kwargs)
        self.config_key = config_key


# ===========================================
# AUTHENTICATION & AUTHORIZATION
# ===========================================

class AuthenticationException(HUPlatformException):
    """Authentication-related exceptions."""
    
    def __init__(self, message: str, **kwargs):
        # Remove error_code from kwargs if present to avoid duplicate argument
        kwargs.pop('error_code', None)
        super().__init__(message, error_code=ErrorCode.AUTHENTICATION_FAILED, **kwargs)


class AuthorizationException(HUPlatformException):
    """Authorization-related exceptions."""
    
    def __init__(
        self,
        message: str,
        required_permission: Optional[str] = None,
        error_code: Optional[ErrorCode] = None,
        **kwargs,
    ):
        # Callers override the code (e.g. INSUFFICIENT_PERMISSIONS), so it must be
        # named here instead of arriving in **kwargs and colliding with the default.
        super().__init__(
            message,
            error_code=error_code or ErrorCode.AUTHORIZATION_DENIED,
            **kwargs,
        )
        self.required_permission = required_permission


class TokenException(AuthenticationException):
    """JWT token-related exceptions."""
    
    def __init__(self, message: str, token_type: Optional[str] = None, **kwargs):
        super().__init__(message, **kwargs)
        self.token_type = token_type


# ===========================================
# VALIDATION EXCEPTIONS
# ===========================================

class ValidationException(HUPlatformException):
    """Input validation exceptions."""
    
    def __init__(
        self,
        message: str,
        error_code: Optional[ErrorCode] = None,
        field: Optional[str] = None,
        http_status: Optional[int] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs,
    ):
        # Remove error_code from kwargs if present to avoid duplicate
        kwargs.pop('error_code', None)
        # Use provided error_code or default to VALIDATION_ERROR
        final_error_code = error_code or ErrorCode.VALIDATION_ERROR
        super().__init__(
            message,
            error_code=final_error_code,
            http_status=http_status,
            headers=headers,
            **kwargs,
        )
        self.field = field


class BusinessLogicException(HUPlatformException):
    """Business rule violation exceptions."""
    
    def __init__(
        self,
        message: str,
        error_code: Optional[ErrorCode] = None,
        rule: Optional[str] = None,
        http_status: Optional[int] = None,
        headers: Optional[Dict[str, str]] = None,
        **kwargs,
    ):
        # Remove error_code from kwargs if present to avoid duplicate
        kwargs.pop('error_code', None)
        # Use provided error_code or default to BUSINESS_RULE_VIOLATION
        final_error_code = error_code or ErrorCode.BUSINESS_RULE_VIOLATION
        super().__init__(
            message,
            error_code=final_error_code,
            http_status=http_status,
            headers=headers,
            **kwargs,
        )
        self.rule = rule


class DuplicateLeadException(BusinessLogicException):
    """Exception raised when attempting to create a duplicate lead."""
    
    def __init__(
        self, 
        message: str, 
        existing_lead_id: Optional[str] = None,
        existing_lead_status: Optional[str] = None,
        phone: Optional[str] = None,
        **kwargs
    ):
        super().__init__(message, error_code=ErrorCode.RESOURCE_ALREADY_EXISTS, **kwargs)
        self.existing_lead_id = existing_lead_id
        self.existing_lead_status = existing_lead_status
        self.phone = phone
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert exception to dictionary with existing lead details."""
        base_dict = super().to_dict()
        base_dict['details'].update({
            'existing_lead_id': self.existing_lead_id,
            'existing_lead_status': self.existing_lead_status,
            'phone': self.phone
        })
        return base_dict


# ===========================================
# RATE LIMITING EXCEPTIONS
# ===========================================

class RateLimitException(HUPlatformException):
    """Rate limiting exceptions."""
    
    def __init__(self, message: str, limit: Optional[int] = None, **kwargs):
        super().__init__(message, ErrorCode.RATE_LIMIT_EXCEEDED, **kwargs)
        self.limit = limit


# ===========================================
# EXCEPTION FACTORY FUNCTIONS
# ===========================================

def create_validation_exception(field: str, message: str) -> ValidationException:
    """Create a validation exception for a specific field."""
    return ValidationException(f"Validation error for field '{field}': {message}", field=field)


def create_external_api_exception(service: str, message: str) -> ExternalAPIException:
    """Create an external API exception."""
    return ExternalAPIException(f"External API error for '{service}': {message}", service=service)
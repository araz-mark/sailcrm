"""
Shared utility functions for the SIAL Accountants website API.
Common utilities for data validation, string/date operations, and response building.
"""

import re
import uuid
import hmac
import hashlib
import secrets
import string
from typing import Any, Dict, List, Optional, Union, Tuple, Callable
from datetime import datetime, date, time, timedelta
from decimal import Decimal
from enum import Enum
import json
import base64
from urllib.parse import urlencode, parse_qs, urlparse
import phonenumbers
from email_validator import validate_email, EmailNotValidError
import pytz

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import (
    ValidationException,
    BusinessLogicException,
)
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)


def normalise_phone(raw: Optional[str], region: str = "GB") -> Optional[str]:
    """Return E.164 for a dialable number, else ``None``.

    ``None`` is never an error: a lead with a typo'd number is still worth
    keeping, so callers store the raw text too and leave the normalised column
    empty. Shared by website intake and booking, which both need the same
    de-duplication key for "is this the same person?".
    """
    candidate = (raw or "").strip()
    if not candidate:
        return None

    # Try what was typed first, then a digits-only form ("(020) 8532 9999" and
    # "0208 532 9999" both parse once separators are gone).
    attempts = [candidate, re.sub(r"[^\d+]", "", candidate)]
    # A UK mobile is often quoted without its trunk zero ("798 003 9873" on a
    # contact card, or a number read out by a client). ``phonenumbers`` will not
    # guess the missing national prefix, so the enquiry would otherwise keep a
    # raw-only number that no phone search or call link can use.
    digits = re.sub(r"\D", "", candidate)
    if region == "GB" and len(digits) == 10 and digits.startswith("7"):
        attempts.append(f"0{digits}")
    for value in attempts:
        if not value:
            continue
        if value.startswith("00"):
            value = f"+{value[2:]}"
        try:
            parsed = phonenumbers.parse(value, region)
        except phonenumbers.NumberParseException:
            continue
        if phonenumbers.is_valid_number(parsed):
            return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    return None


def normalise_email(raw: Optional[str]) -> Optional[str]:
    """Lower-cased address when it parses, else ``None`` (never raises)."""
    candidate = (raw or "").strip()
    if not candidate:
        return None
    try:
        validated = validate_email(candidate, check_deliverability=False)
    except EmailNotValidError:
        return None
    return validated.normalized.lower()


def hash_client_ip(client_ip: Optional[str], secret: Optional[str] = None) -> Optional[str]:
    """Salted digest of a caller's address, never the address itself.

    A hash is enough to spot a burst from one source, and the HMAC key is a
    deployment secret, so the digest cannot be reversed by enumerating IPv4.
    """
    if not client_ip or not client_ip.strip():
        return None
    key = secret or get_config().auth.jwt_secret_key
    digest = hmac.new(key.encode("utf-8"), client_ip.strip().encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()[:32]


# ===========================================
# DATA VALIDATION HELPERS
# ===========================================

class ValidationResult:
    """Result of validation operation."""
    
    def __init__(self, is_valid: bool, errors: List[str] = None, warnings: List[str] = None):
        self.is_valid = is_valid
        self.errors = errors or []
        self.warnings = warnings or []
    
    def add_error(self, error: str) -> None:
        """Add validation error."""
        self.errors.append(error)
        self.is_valid = False
    
    def add_warning(self, warning: str) -> None:
        """Add validation warning."""
        self.warnings.append(warning)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "is_valid": self.is_valid,
            "errors": self.errors,
            "warnings": self.warnings
        }


class DataValidator:
    """Centralized data validation utilities."""
    
    @staticmethod
    def validate_required_fields(data: Dict[str, Any], required_fields: List[str]) -> ValidationResult:
        """Validate that all required fields are present."""
        result = ValidationResult(True)
        
        for field in required_fields:
            if field not in data or data[field] is None or data[field] == "":
                result.add_error(f"Required field '{field}' is missing or empty")
        
        return result
    
    @staticmethod
    def validate_email_address(email: str) -> ValidationResult:
        """Validate email address format."""
        result = ValidationResult(True)
        
        if not email or not isinstance(email, str):
            result.add_error("Email address is required")
            return result
        
        try:
            # Syntax only: ``check_deliverability`` performs a DNS/MX lookup on
            # every call, which added seconds to each sign-in and rejected
            # reserved domains. Deliverability is not ours to assert here.
            validate_email(email, check_deliverability=False)
        except EmailNotValidError as e:
            result.add_error(f"Invalid email format: {str(e)}")
        
        return result
    
    @staticmethod
    def validate_phone_number(phone: str, country_code: str = "SA") -> ValidationResult:
        """Validate phone number format."""
        result = ValidationResult(True)
        
        if not phone or not isinstance(phone, str):
            result.add_error("Phone number is required")
            return result
        
        try:
            parsed_phone = phonenumbers.parse(phone, country_code)
            if not phonenumbers.is_valid_number(parsed_phone):
                result.add_error("Invalid phone number format")
        except phonenumbers.NumberParseException as e:
            result.add_error(f"Phone number parsing error: {str(e)}")
        
        return result
    
    @staticmethod
    def validate_password_strength(password: str) -> ValidationResult:
        """Validate password strength based on config."""
        result = ValidationResult(True)
        config = get_config()
        auth_config = config.auth
        
        if not password or not isinstance(password, str):
            result.add_error("Password is required")
            return result
        
        # Check password length in bytes (bcrypt has 72-byte limit)
        password_bytes = password.encode('utf-8')
        password_byte_length = len(password_bytes)
        BCRYPT_MAX_BYTES = 72
        
        # Warn if password is very long (but allow it - we'll handle it in hashing)
        if password_byte_length > BCRYPT_MAX_BYTES:
            # We'll pre-hash long passwords, but warn user
            result.add_warning(f"Password is longer than {BCRYPT_MAX_BYTES} bytes. It will be pre-hashed for security.")
        
        if len(password) < auth_config.password_min_length:
            result.add_error(f"Password must be at least {auth_config.password_min_length} characters long")
        
        # Maximum reasonable password length (1000 characters)
        MAX_PASSWORD_LENGTH = 1000
        if len(password) > MAX_PASSWORD_LENGTH:
            result.add_error(f"Password cannot exceed {MAX_PASSWORD_LENGTH} characters")
        
        if auth_config.password_require_uppercase and not re.search(r'[A-Z]', password):
            result.add_error("Password must contain at least one uppercase letter")
        
        if auth_config.password_require_lowercase and not re.search(r'[a-z]', password):
            result.add_error("Password must contain at least one lowercase letter")
        
        if auth_config.password_require_numbers and not re.search(r'\d', password):
            result.add_error("Password must contain at least one number")
        
        if auth_config.password_require_special_chars and not re.search(r'[!@#$%^&*(),.?":{}|<>]', password):
            result.add_error("Password must contain at least one special character")
        
        return result
    
    @staticmethod
    def validate_date_range(start_date: Union[str, date, datetime], end_date: Union[str, date, datetime]) -> ValidationResult:
        """Validate date range for bookings."""
        result = ValidationResult(True)
        
        try:
            # Convert to datetime objects
            if isinstance(start_date, str):
                start_date = datetime.fromisoformat(start_date)
            elif isinstance(start_date, date):
                start_date = datetime.combine(start_date, time.min)
            
            if isinstance(end_date, str):
                end_date = datetime.fromisoformat(end_date)
            elif isinstance(end_date, date):
                end_date = datetime.combine(end_date, time.min)
            
            if start_date >= end_date:
                result.add_error("End date must be after start date")
            
            # Check if dates are in the past
            now = datetime.now()
            if start_date < now:
                result.add_error("Start date cannot be in the past")
            
        except ValueError as e:
            result.add_error(f"Invalid date format: {str(e)}")
        
        return result
    
    @staticmethod
    def validate_currency_amount(amount: Union[str, int, float, Decimal], currency: str = "SAR") -> ValidationResult:
        """Validate currency amount."""
        result = ValidationResult(True)
        
        try:
            if isinstance(amount, str):
                amount = Decimal(amount)
            elif isinstance(amount, (int, float)):
                amount = Decimal(str(amount))
            
            if amount < 0:
                result.add_error("Amount cannot be negative")
            
            if amount > Decimal('999999.99'):
                result.add_error("Amount exceeds maximum limit")
            
        except (ValueError, TypeError) as e:
            result.add_error(f"Invalid amount format: {str(e)}")
        
        return result


# ===========================================
# STRING UTILITIES
# ===========================================

class StringUtils:
    """String manipulation utilities."""
    
    @staticmethod
    def generate_uuid() -> str:
        """Generate a UUID string."""
        return str(uuid.uuid4())
    
    @staticmethod
    def generate_short_id(length: int = 8) -> str:
        """Generate a short alphanumeric ID."""
        return ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(length))
    
    @staticmethod
    def generate_api_key(prefix: str = "hu") -> str:
        """Generate an API key."""
        random_part = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(32))
        return f"{prefix}_{random_part}"
    
    @staticmethod
    def slugify(text: str) -> str:
        """Convert text to URL-friendly slug."""
        if not text:
            return ""
        
        # Convert to lowercase and replace spaces with hyphens
        slug = re.sub(r'[^\w\s-]', '', text.lower())
        slug = re.sub(r'[-\s]+', '-', slug)
        return slug.strip('-')
    
    @staticmethod
    def mask_sensitive_data(data: str, visible_chars: int = 4) -> str:
        """Mask sensitive data like credit cards, emails."""
        if not data or len(data) <= visible_chars:
            return "*" * len(data) if data else ""
        
        return data[:visible_chars] + "*" * (len(data) - visible_chars)
    
    @staticmethod
    def format_phone_number(phone: str, country_code: str = "SA") -> str:
        """Format phone number to international format."""
        try:
            parsed_phone = phonenumbers.parse(phone, country_code)
            return phonenumbers.format_number(parsed_phone, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
        except phonenumbers.NumberParseException:
            return phone
    
    @staticmethod
    def extract_domain(email: str) -> str:
        """Extract domain from email address."""
        if "@" in email:
            return email.split("@")[1]
        return ""
    
    @staticmethod
    def truncate_text(text: str, max_length: int = 100, suffix: str = "...") -> str:
        """Truncate text to specified length."""
        if not text or len(text) <= max_length:
            return text
        
        return text[:max_length - len(suffix)] + suffix


# ===========================================
# DATE/TIME UTILITIES
# ===========================================

class DateTimeUtils:
    """Date and time manipulation utilities."""
    
    @staticmethod
    def get_current_utc() -> datetime:
        """Get current UTC datetime."""
        return datetime.utcnow()
    
    @staticmethod
    def get_current_timezone() -> str:
        """Get the default timezone used for display (Asia/Riyadh)."""
        return "Asia/Riyadh"
    
    @staticmethod
    def convert_to_timezone(dt: datetime, timezone: str = "Asia/Riyadh") -> datetime:
        """Convert datetime to specific timezone."""
        tz = pytz.timezone(timezone)
        return dt.astimezone(tz)
    
    @staticmethod
    def format_datetime(dt: datetime, format_str: str = "%Y-%m-%d %H:%M:%S") -> str:
        """Format datetime to string."""
        return dt.strftime(format_str)
    
    @staticmethod
    def parse_datetime(date_str: str, format_str: str = "%Y-%m-%d %H:%M:%S") -> datetime:
        """Parse string to datetime."""
        return datetime.strptime(date_str, format_str)
    
    @staticmethod
    def calculate_age(birth_date: date) -> int:
        """Calculate age from birth date."""
        today = date.today()
        age = today.year - birth_date.year
        if today.month < birth_date.month or (today.month == birth_date.month and today.day < birth_date.day):
            age -= 1
        return age
    
    @staticmethod
    def add_business_days(start_date: date, days: int) -> date:
        """Add business days to a date (excluding weekends)."""
        current_date = start_date
        added_days = 0
        
        while added_days < days:
            current_date += timedelta(days=1)
            if current_date.weekday() < 5:  # Monday = 0, Sunday = 6
                added_days += 1
        
        return current_date


# ===========================================
# RESPONSE BUILDERS
# ===========================================

class APIResponse:
    """Standardized API response builder."""
    
    @staticmethod
    def success(
        data: Any = None,
        message: str = "Success",
        status_code: int = 200,
        meta: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """Build success response."""
        response = {
            "success": True,
            "message": message,
            "data": data,
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }
        
        if meta:
            response["meta"] = meta
        
        return response
    
    @staticmethod
    def error(
        message: str = "Error",
        error_code: str = "1000",
        details: Dict[str, Any] = None,
        status_code: int = 400
    ) -> Dict[str, Any]:
        """Build error response."""
        response = {
            "success": False,
            "message": message,
            "error_code": error_code,
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }
        
        if details:
            response["details"] = details
        
        return response
    
    @staticmethod
    def paginated(
        data: List[Any],
        page: int,
        per_page: int,
        total: int,
        message: str = "Success"
    ) -> Dict[str, Any]:
        """Build paginated response."""
        total_pages = (total + per_page - 1) // per_page
        
        return {
            "success": True,
            "message": message,
            "data": data,
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total": total,
                "total_pages": total_pages,
                "has_next": page < total_pages,
                "has_prev": page > 1
            },
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }
    
    @staticmethod
    def validation_error(
        errors: List[str],
        field_errors: Dict[str, List[str]] = None
    ) -> Dict[str, Any]:
        """Build validation error response."""
        response = {
            "success": False,
            "message": "Validation failed",
            "error_code": "4000",
            "errors": errors,
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }
        
        if field_errors:
            response["field_errors"] = field_errors
        
        return response


class PaginationHelper:
    """Pagination utilities."""
    
    @staticmethod
    def calculate_offset(page: int, per_page: int) -> int:
        """Calculate database offset for pagination."""
        return (page - 1) * per_page
    
    @staticmethod
    def validate_pagination_params(page: int, per_page: int, max_per_page: int = 100) -> Tuple[int, int]:
        """Validate and normalize pagination parameters."""
        page = max(1, page)
        per_page = max(1, min(per_page, max_per_page))
        return page, per_page
    
    @staticmethod
    def build_pagination_links(
        base_url: str,
        page: int,
        per_page: int,
        total: int,
        **filters
    ) -> Dict[str, Optional[str]]:
        """Build pagination links."""
        total_pages = (total + per_page - 1) // per_page
        
        def build_url(p: int) -> str:
            params = {"page": p, "per_page": per_page, **filters}
            return f"{base_url}?{urlencode(params)}"
        
        return {
            "first": build_url(1) if total_pages > 0 else None,
            "prev": build_url(page - 1) if page > 1 else None,
            "next": build_url(page + 1) if page < total_pages else None,
            "last": build_url(total_pages) if total_pages > 0 else None
        }


# ===========================================
# SECURITY UTILITIES
# ===========================================

class SecurityUtils:
    """Security-related utilities."""
    
    @staticmethod
    def hash_password(password: str) -> str:
        """
        Hash password using bcrypt (via passlib).
        
        This is more secure than PBKDF2 and is the industry standard.
        
        Note: bcrypt has a 72-byte limit. For passwords longer than 72 bytes,
        we fall back to PBKDF2 or pre-hash with SHA-256 before bcrypt.
        """
        if not password:
            raise ValueError("Password cannot be empty")
        
        # Check password length in bytes
        password_bytes = password.encode('utf-8')
        password_byte_length = len(password_bytes)
        
        # bcrypt has a 72-byte limit
        BCRYPT_MAX_LENGTH = 72
        
        try:
            from passlib.context import CryptContext
            
            # If password is longer than 72 bytes, pre-hash with SHA-256
            # This allows us to use bcrypt for any password length
            if password_byte_length > BCRYPT_MAX_LENGTH:
                # Pre-hash with SHA-256 to reduce to 32 bytes (well under 72-byte limit)
                pre_hash = hashlib.sha256(password_bytes).hexdigest()
                # Use bcrypt on the pre-hashed value
                pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
                # Prefix with special marker to indicate pre-hashed password
                bcrypt_hash = pwd_context.hash(pre_hash)
                return f"$pbkdf2-sha256$pre-hashed${bcrypt_hash}"
            else:
                # Password is within bcrypt limit, hash directly
                pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
                return pwd_context.hash(password)
        except (ValueError, TypeError) as e:
            # If bcrypt fails (e.g., password too long or other issues), fall back to PBKDF2
            logger.warning(f"bcrypt hashing failed: {e}, falling back to PBKDF2")
            salt = secrets.token_hex(16)
            pwd_hash = hashlib.pbkdf2_hmac('sha256', password_bytes, salt.encode(), 100000)
            return f"{salt}:{pwd_hash.hex()}"
        except ImportError:
            # Fallback to PBKDF2 if passlib is not available
            logger.warning("passlib not available, using PBKDF2 fallback")
            salt = secrets.token_hex(16)
            pwd_hash = hashlib.pbkdf2_hmac('sha256', password_bytes, salt.encode(), 100000)
            return f"{salt}:{pwd_hash.hex()}"
        except Exception as e:
            # Any other error, fall back to PBKDF2
            logger.error(f"Password hashing error: {e}, falling back to PBKDF2")
            salt = secrets.token_hex(16)
            pwd_hash = hashlib.pbkdf2_hmac('sha256', password_bytes, salt.encode(), 100000)
            return f"{salt}:{pwd_hash.hex()}"
    
    @staticmethod
    def verify_password(password: str, hashed_password: str) -> bool:
        """
        Verify password against hash using bcrypt (via passlib).
        
        Supports:
        - bcrypt (new format)
        - bcrypt with pre-hashed long passwords (prefixed with $pbkdf2-sha256$pre-hashed$)
        - Legacy PBKDF2 hashes (salt:hash format)
        """
        if not password or not hashed_password:
            return False
        
        password_bytes = password.encode('utf-8')
        BCRYPT_MAX_LENGTH = 72
        
        try:
            from passlib.context import CryptContext
            from passlib.exc import UnknownHashError
            
            # Check if it's a pre-hashed bcrypt password (for long passwords)
            if hashed_password.startswith('$pbkdf2-sha256$pre-hashed$'):
                # Extract the bcrypt hash part
                bcrypt_hash = hashed_password.replace('$pbkdf2-sha256$pre-hashed$', '')
                # Pre-hash the password with SHA-256
                pre_hash = hashlib.sha256(password_bytes).hexdigest()
                # Verify against bcrypt hash
                pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
                return pwd_context.verify(pre_hash, bcrypt_hash)
            
            # Try bcrypt first (new format)
            try:
                pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
                return pwd_context.verify(password, hashed_password)
            except UnknownHashError:
                # If bcrypt can't identify the hash, try legacy PBKDF2
                # Check if it's the old PBKDF2 format (salt:hash)
                if ':' in hashed_password and not hashed_password.startswith('$2'):
                    # This is likely the old PBKDF2 format
                    try:
                        salt, pwd_hash = hashed_password.split(':', 1)  # Split only on first ':'
                        pwd_hash = bytes.fromhex(pwd_hash)
                        new_hash = hashlib.pbkdf2_hmac('sha256', password_bytes, salt.encode(), 100000)
                        return pwd_hash == new_hash
                    except (ValueError, TypeError) as e:
                        logger.warning(f"Password hash format not recognized: {type(e).__name__}: {e}")
                        return False
                else:
                    # Unknown hash format
                    logger.warning(f"Unknown password hash format")
                    return False
            except (ValueError, TypeError) as e:
                # Other passlib errors - try legacy format
                if ':' in hashed_password and not hashed_password.startswith('$2'):
                    try:
                        salt, pwd_hash = hashed_password.split(':', 1)
                        pwd_hash = bytes.fromhex(pwd_hash)
                        new_hash = hashlib.pbkdf2_hmac('sha256', password_bytes, salt.encode(), 100000)
                        return pwd_hash == new_hash
                    except (ValueError, TypeError):
                        return False
                return False
        except ImportError:
            # Fallback to PBKDF2 if passlib is not available
            try:
                if ':' not in hashed_password:
                    return False
                salt, pwd_hash = hashed_password.split(':', 1)
                pwd_hash = bytes.fromhex(pwd_hash)
                new_hash = hashlib.pbkdf2_hmac('sha256', password_bytes, salt.encode(), 100000)
                return pwd_hash == new_hash
            except (ValueError, TypeError):
                return False
        except Exception as e:
            logger.error(f"Password verification error: {e}")
            return False
    
    @staticmethod
    def generate_secure_token(length: int = 32) -> str:
        """Generate secure random token."""
        return secrets.token_urlsafe(length)
    
    @staticmethod
    def sanitize_input(text: str) -> str:
        """Sanitize user input to prevent XSS."""
        if not text:
            return ""
        
        # Remove potentially dangerous characters
        sanitized = re.sub(r'[<>"\']', '', text)
        return sanitized.strip()
    
    @staticmethod
    def validate_csrf_token(token: str, session_token: str) -> bool:
        """Validate CSRF token."""
        return token and session_token and token == session_token


# ===========================================
# BUSINESS LOGIC UTILITIES
# ===========================================

class BusinessUtils:
    """Formatting helpers shared by the website services."""
    
    @staticmethod
    def format_currency(amount: Decimal, currency: str = "SAR") -> str:
        """Format currency amount for display."""
        return f"{amount:,.2f} {currency}"


# ===========================================
# CONVENIENCE FUNCTIONS
# ===========================================

def validate_and_raise(data: Dict[str, Any], required_fields: List[str]) -> None:
    """Validate data and raise exception if invalid."""
    result = DataValidator.validate_required_fields(data, required_fields)
    if not result.is_valid:
        raise ValidationException(
            f"Validation failed: {', '.join(result.errors)}",
            details={"errors": result.errors}
        )


def safe_json_loads(json_str: str, default: Any = None) -> Any:
    """Safely parse JSON string."""
    try:
        return json.loads(json_str)
    except (json.JSONDecodeError, TypeError):
        return default


def safe_json_dumps(data: Any, default: str = "{}") -> str:
    """Safely serialize data to JSON."""
    try:
        return json.dumps(data, default=str)
    except (TypeError, ValueError):
        return default


def retry_on_exception(
    func: Callable,
    max_retries: int = 3,
    delay: float = 1.0,
    exceptions: Tuple = (Exception,)
) -> Any:
    """Retry function on exception."""
    import time
    
    for attempt in range(max_retries):
        try:
            return func()
        except exceptions as e:
            if attempt == max_retries - 1:
                raise e
            time.sleep(delay * (2 ** attempt))  # Exponential backoff


# ===========================================
# EXAMPLE USAGE
# ===========================================

if __name__ == "__main__":
    # Test validation
    data = {"email": "test@example.com", "phone": "+966501234567"}
    result = DataValidator.validate_email_address(data["email"])
    print(f"Email validation: {result.to_dict()}")
    
    # Test string utilities
    api_key = StringUtils.generate_api_key("hu")
    print(f"Generated API key: {api_key}")
    
    # Test date utilities
    now = DateTimeUtils.get_current_utc()
    print(f"Current UTC: {DateTimeUtils.format_datetime(now)}")
    
    # Test response builder
    response = APIResponse.success(
        data={"id": 123, "name": "Test"},
        message="User created successfully"
    )
    print(f"API Response: {json.dumps(response, indent=2)}")

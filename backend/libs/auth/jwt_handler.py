"""
JWT token handler for the SIAL Accountants API.
Handles token creation, validation, and decoding for staff authentication.

Tokens carry ``user_id``, ``email`` and ``role`` only — the company is a single
organisation, so there is no tenant claim.
"""

import jwt
from datetime import datetime, timedelta
from typing import Dict, Any, Optional
from uuid import UUID

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import TokenException, ErrorCode
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)


class JWTHandler:
    """JWT token handler for authentication."""
    
    def __init__(self):
        """Initialize JWT handler with configuration."""
        self.config = get_config()
        self.auth_config = self.config.auth
        self.secret_key = self.auth_config.jwt_secret_key
        self.algorithm = self.auth_config.jwt_algorithm
        self.access_token_expire_minutes = self.auth_config.jwt_access_token_expire_minutes
        self.refresh_token_expire_days = self.auth_config.jwt_refresh_token_expire_days
    
    def create_access_token(self, payload: Dict[str, Any]) -> str:
        """
        Create an access token with user information.
        
        Args:
            payload: Dictionary containing user_id, email, role
        
        Returns:
            Encoded JWT access token string
        """
        # Create token payload with expiry
        expire = datetime.utcnow() + timedelta(minutes=self.access_token_expire_minutes)
        
        token_payload = {
            **payload,
            "exp": expire,
            "iat": datetime.utcnow(),
            "type": "access"
        }
        
        # Encode token
        token = jwt.encode(token_payload, self.secret_key, algorithm=self.algorithm)
        logger.debug(f"Created access token for user: {payload.get('user_id')}")
        
        return token
    
    def create_refresh_token(self, payload: Dict[str, Any]) -> str:
        """
        Create a refresh token with user information.
        
        Args:
            payload: Dictionary containing user_id, email, role
        
        Returns:
            Encoded JWT refresh token string
        """
        # Create token payload with expiry
        expire = datetime.utcnow() + timedelta(days=self.refresh_token_expire_days)
        
        token_payload = {
            **payload,
            "exp": expire,
            "iat": datetime.utcnow(),
            "type": "refresh"
        }
        
        # Encode token
        token = jwt.encode(token_payload, self.secret_key, algorithm=self.algorithm)
        logger.debug(f"Created refresh token for user: {payload.get('user_id')}")
        
        return token
    
    def decode_token(self, token: str) -> Dict[str, Any]:
        """
        Decode and validate a JWT token.
        
        Args:
            token: JWT token string to decode
        
        Returns:
            Decoded token payload
        
        Raises:
            TokenException: If token is invalid, expired, or malformed
        """
        try:
            # Decode token
            payload = jwt.decode(
                token,
                self.secret_key,
                algorithms=[self.algorithm]
            )
            
            logger.debug(f"Decoded token for user: {payload.get('user_id')}")
            return payload
            
        except jwt.ExpiredSignatureError:
            logger.warning("Token has expired")
            raise TokenException(
                "Token has expired",
                token_type="access",
                error_code=ErrorCode.TOKEN_EXPIRED
            )
        except jwt.InvalidTokenError as e:
            logger.warning(f"Invalid token: {str(e)}")
            raise TokenException(
                f"Invalid token: {str(e)}",
                token_type="access",
                error_code=ErrorCode.TOKEN_INVALID
            )
        except Exception as e:
            logger.error(f"Token decoding error: {str(e)}")
            raise TokenException(
                f"Token decoding failed: {str(e)}",
                token_type="access",
                error_code=ErrorCode.TOKEN_INVALID
            )
    
    def get_current_user_token(self, token: str) -> Dict[str, Any]:
        """
        Extract user information from token.
        
        Args:
            token: JWT token string
        
        Returns:
            Dictionary with user_id, email, role
        """
        payload = self.decode_token(token)

        # Extract user information
        user_info = {
            "user_id": str(payload.get("user_id", "")),
            "email": payload.get("email", ""),
            "role": payload.get("role", ""),
            "token_type": payload.get("type", "access")
        }

        # Validate required fields
        if not user_info["user_id"]:
            raise TokenException(
                "Token missing required user information",
                token_type=payload.get("type", "access"),
                error_code=ErrorCode.TOKEN_INVALID
            )
        
        return user_info
    
    def verify_token(self, token: str) -> bool:
        """
        Verify that a token is valid.
        
        Args:
            token: JWT token string to verify
        
        Returns:
            True if token is valid, False otherwise
        """
        try:
            self.decode_token(token)
            return True
        except TokenException:
            return False
    
    def create_token_pair(self, user_data: Dict[str, Any]) -> Dict[str, str]:
        """
        Create both access and refresh tokens for a user.
        
        Args:
            user_data: Dictionary containing user_id, email, role
        
        Returns:
            Dictionary with 'access_token' and 'refresh_token'
        """
        # Prepare payload for tokens
        payload = {
            "user_id": str(user_data["user_id"]),
            "email": user_data["email"],
            "role": user_data["role"],
        }
        
        access_token = self.create_access_token(payload)
        refresh_token = self.create_refresh_token(payload)
        
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer"
        }


# Global JWT handler instance
_jwt_handler: Optional[JWTHandler] = None


def get_jwt_handler() -> JWTHandler:
    """Get the global JWT handler instance."""
    global _jwt_handler
    if _jwt_handler is None:
        _jwt_handler = JWTHandler()
    return _jwt_handler


# Convenience functions
def create_access_token(payload: Dict[str, Any]) -> str:
    """Create an access token."""
    return get_jwt_handler().create_access_token(payload)


def create_refresh_token(payload: Dict[str, Any]) -> str:
    """Create a refresh token."""
    return get_jwt_handler().create_refresh_token(payload)


def decode_token(token: str) -> Dict[str, Any]:
    """Decode and validate a JWT token."""
    return get_jwt_handler().decode_token(token)


def get_current_user_token(token: str) -> Dict[str, Any]:
    """Extract user information from token."""
    return get_jwt_handler().get_current_user_token(token)


def verify_token(token: str) -> bool:
    """Verify that a token is valid."""
    return get_jwt_handler().verify_token(token)


def create_token_pair(user_data: Dict[str, Any]) -> Dict[str, str]:
    """Create both access and refresh tokens for a user."""
    return get_jwt_handler().create_token_pair(user_data)

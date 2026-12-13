"""
Multi-tenant context management for Hajj & Umrah Platform.
Handles tenant ID resolution, RLS helpers, and tenant isolation.
"""

import asyncio
import logging
from typing import Optional, Dict, Any, List, Union, Callable, Awaitable
from contextvars import ContextVar
from datetime import datetime, timedelta
from enum import Enum
import json

from backend.libs.common.config import get_config
from backend.libs.common.exceptions import (
    TenantException,
    TenantIsolationException,
    ValidationException,
    DatabaseException
)
from backend.libs.common.logging import get_logger, setup_request_logging
from backend.libs.common.utils import DataValidator, StringUtils, DateTimeUtils
from backend.libs.db.connection import get_db_connection

logger = get_logger(__name__)

# Context variables for tenant management
current_tenant_var: ContextVar[Optional[str]] = ContextVar('current_tenant', default=None)
tenant_context_var: ContextVar[Optional[Dict[str, Any]]] = ContextVar('tenant_context', default=None)
tenant_user_var: ContextVar[Optional[str]] = ContextVar('tenant_user', default=None)


class TenantStatus(str, Enum):
    """Tenant status enumeration."""
    ACTIVE = "active"
    EXPIRED = "expired"
    SUSPENDED = "suspended"
    CANCELLED = "cancelled"
    PENDING = "pending"


class TenantTier(str, Enum):
    """Tenant subscription tier enumeration."""
    FREE = "free"
    BASIC = "basic"
    PREMIUM = "premium"
    ENTERPRISE = "enterprise"


class TenantContext:
    """Multi-tenant context manager."""
    
    def __init__(self, tenant_id: str, user_id: Optional[str] = None):
        """Initialize tenant context."""
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.context_data: Dict[str, Any] = {}
        self._tenant_info: Optional[Dict[str, Any]] = None
        self._quota_info: Optional[Dict[str, Any]] = None
        self._subscription_info: Optional[Dict[str, Any]] = None
    
    async def load_tenant_info(self) -> Dict[str, Any]:
        """Load tenant information from database."""
        if self._tenant_info is None:
            try:
                async with get_db_connection(self.tenant_id) as conn:
                    result = await conn.fetchrow(
                        "SELECT * FROM tenants WHERE tenant_id = %s",
                        (self.tenant_id,)
                    )
                    
                    if not result:
                        raise TenantException(f"Tenant {self.tenant_id} not found", tenant_id=self.tenant_id)
                    
                    self._tenant_info = dict(result)
                    logger.info(f"Loaded tenant info for {self.tenant_id}")
                    
            except Exception as e:
                logger.error(f"Failed to load tenant info: {e}")
                raise DatabaseException(f"Failed to load tenant info: {str(e)}")
        
        return self._tenant_info
    
    async def load_quota_info(self) -> Dict[str, Any]:
        """Return placeholder quota info (per-tenant quotas are not stored in the database)."""
        if self._quota_info is None:
            self._quota_info = {
                "tenant_id": self.tenant_id,
                "max_users": 0,
                "current_users": 0,
                "max_bookings": 0,
                "current_bookings": 0,
                "max_storage_mb": 0,
                "current_storage_mb": 0,
            }
        return self._quota_info
    
    async def load_subscription_info(self) -> Dict[str, Any]:
        """Load tenant subscription information."""
        if self._subscription_info is None:
            try:
                async with get_db_connection(self.tenant_id) as conn:
                    result = await conn.fetchrow(
                        "SELECT * FROM tenant_subscriptions WHERE tenant_id = %s ORDER BY created_at DESC LIMIT 1",
                        (self.tenant_id,)
                    )
                    
                    if not result:
                        raise TenantException(f"No subscription found for tenant {self.tenant_id}", tenant_id=self.tenant_id)
                    
                    self._subscription_info = dict(result)
                    logger.info(f"Loaded subscription info for {self.tenant_id}")
                    
            except Exception as e:
                logger.error(f"Failed to load subscription info: {e}")
                raise DatabaseException(f"Failed to load subscription info: {str(e)}")
        
        return self._subscription_info
    
    async def validate_tenant_access(self) -> bool:
        """Validate that tenant has access to the system."""
        try:
            tenant_info = await self.load_tenant_info()
            subscription_info = await self.load_subscription_info()

            status_raw = str(tenant_info.get("status") or "").upper()
            if status_raw != TenantStatus.ACTIVE.value.upper():
                raise TenantException(
                    f"Tenant {self.tenant_id} is not active (status: {tenant_info.get('status')})",
                    tenant_id=self.tenant_id
                )

            if subscription_info.get("expires_at"):
                expires_at = subscription_info["expires_at"]
                if isinstance(expires_at, str):
                    expires_at = datetime.fromisoformat(expires_at)

                if expires_at < datetime.utcnow():
                    raise TenantException(
                        f"Tenant {self.tenant_id} subscription has expired",
                        tenant_id=self.tenant_id
                    )

            trial_end = subscription_info.get("trial_ends_at")
            if trial_end:
                if isinstance(trial_end, str):
                    trial_end = datetime.fromisoformat(trial_end)
                if trial_end < datetime.utcnow():
                    raise TenantException(
                        f"Tenant {self.tenant_id} trial period has ended",
                        tenant_id=self.tenant_id
                    )

            logger.info(f"Tenant {self.tenant_id} access validated successfully")
            return True

        except TenantException:
            raise
        except Exception as e:
            logger.error(f"Failed to validate tenant access: {e}")
            raise DatabaseException(f"Failed to validate tenant access: {str(e)}")
    
    async def check_quota(self, quota_type: str, requested_amount: int = 1) -> bool:
        """Quota enforcement is not backed by tenant_quotas; allow requests by default."""
        return True
    
    async def update_quota_usage(self, quota_type: str, amount: int) -> None:
        """No-op: tenant_quotas table was removed."""
        return None
    
    def get_context_data(self) -> Dict[str, Any]:
        """Get current context data."""
        return {
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "context_data": self.context_data,
            "tenant_info": self._tenant_info,
            "quota_info": self._quota_info,
            "subscription_info": self._subscription_info
        }


class TenantContextManager:
    """Manager for tenant context operations."""
    
    def __init__(self):
        """Initialize tenant context manager."""
        self.config = get_config()
        self._active_contexts: Dict[str, TenantContext] = {}
    
    async def create_context(self, tenant_id: str, user_id: Optional[str] = None) -> TenantContext:
        """Create a new tenant context."""
        # Validate tenant ID format
        validation_result = DataValidator.validate_tenant_id(tenant_id)
        if not validation_result.is_valid:
            raise ValidationException(
                f"Invalid tenant ID format: {', '.join(validation_result.errors)}"
            )
        
        # Create context
        context = TenantContext(tenant_id, user_id)
        
        # Validate tenant access
        await context.validate_tenant_access()
        
        # Store context
        self._active_contexts[tenant_id] = context
        
        # Set context variables
        current_tenant_var.set(tenant_id)
        tenant_user_var.set(user_id)
        
        logger.info(f"Created tenant context for {tenant_id}")
        return context
    
    async def get_context(self, tenant_id: str) -> Optional[TenantContext]:
        """Get existing tenant context."""
        return self._active_contexts.get(tenant_id)
    
    async def clear_context(self, tenant_id: str) -> None:
        """Clear tenant context."""
        if tenant_id in self._active_contexts:
            del self._active_contexts[tenant_id]
        
        if current_tenant_var.get() == tenant_id:
            current_tenant_var.set(None)
            tenant_user_var.set(None)
        
        logger.info(f"Cleared tenant context for {tenant_id}")
    
    async def get_current_tenant(self) -> Optional[str]:
        """Get current tenant ID from context."""
        return current_tenant_var.get()
    
    async def get_current_user(self) -> Optional[str]:
        """Get current user ID from context."""
        return tenant_user_var.get()


class RLSHelper:
    """Row Level Security helper functions."""
    
    @staticmethod
    async def set_tenant_context(tenant_id: str) -> None:
        """Set tenant context for RLS."""
        try:
            async with get_db_connection(tenant_id) as conn:
                await conn.execute("SET app.current_tenant_id = %s", (tenant_id,))
                logger.debug(f"Set RLS tenant context: {tenant_id}")
        except Exception as e:
            logger.error(f"Failed to set tenant context: {e}")
            raise DatabaseException(f"Failed to set tenant context: {str(e)}")
    
    @staticmethod
    async def reset_tenant_context() -> None:
        """Reset tenant context for RLS."""
        try:
            async with get_db_connection() as conn:
                await conn.execute("RESET app.current_tenant_id")
                logger.debug("Reset RLS tenant context")
        except Exception as e:
            logger.error(f"Failed to reset tenant context: {e}")
            raise DatabaseException(f"Failed to reset tenant context: {str(e)}")
    
    @staticmethod
    async def get_current_tenant_from_db() -> Optional[str]:
        """Get current tenant ID from database context."""
        try:
            async with get_db_connection() as conn:
                result = await conn.fetchrow("SELECT current_setting('app.current_tenant_id', true) as tenant_id")
                return result["tenant_id"] if result and result["tenant_id"] else None
        except Exception as e:
            logger.error(f"Failed to get current tenant from DB: {e}")
            return None
    
    @staticmethod
    async def validate_tenant_isolation(tenant_id: str, resource_tenant_id: str) -> bool:
        """Validate that resource belongs to tenant."""
        if tenant_id != resource_tenant_id:
            raise TenantIsolationException(
                f"Resource belongs to different tenant (expected: {tenant_id}, actual: {resource_tenant_id})",
                tenant_id=tenant_id
            )
        return True


class TenantQuotaManager:
    """Manager for tenant quota operations."""
    
    def __init__(self, tenant_id: str):
        """Initialize quota manager for tenant."""
        self.tenant_id = tenant_id
        self.context = None
    
    async def __aenter__(self):
        """Async context manager entry."""
        self.context = TenantContext(self.tenant_id)
        await self.context.load_quota_info()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        pass
    
    async def check_and_reserve_quota(self, quota_type: str, amount: int = 1) -> bool:
        """Check quota and reserve it if available."""
        await self.context.check_quota(quota_type, amount)
        await self.context.update_quota_usage(quota_type, amount)
        return True
    
    async def release_quota(self, quota_type: str, amount: int = 1) -> None:
        """Release reserved quota."""
        await self.context.update_quota_usage(quota_type, -amount)
    
    async def get_quota_status(self) -> Dict[str, Any]:
        """Get current quota status."""
        quota_info = await self.context.load_quota_info()
        return {
            "tenant_id": self.tenant_id,
            "quotas": {
                "users": {
                    "current": quota_info.get("current_users", 0),
                    "max": quota_info.get("max_users", 0),
                    "available": quota_info.get("max_users", 0) - quota_info.get("current_users", 0)
                },
                "bookings": {
                    "current": quota_info.get("current_bookings", 0),
                    "max": quota_info.get("max_bookings", 0),
                    "available": quota_info.get("max_bookings", 0) - quota_info.get("current_bookings", 0)
                },
                "storage": {
                    "current": quota_info.get("current_storage_mb", 0),
                    "max": quota_info.get("max_storage_mb", 0),
                    "available": quota_info.get("max_storage_mb", 0) - quota_info.get("current_storage_mb", 0)
                }
            }
        }


# Global tenant context manager
_tenant_manager: Optional[TenantContextManager] = None


def get_tenant_manager() -> TenantContextManager:
    """Get global tenant context manager."""
    global _tenant_manager
    if _tenant_manager is None:
        _tenant_manager = TenantContextManager()
    return _tenant_manager


async def get_current_tenant() -> Optional[str]:
    """Get current tenant ID from context."""
    return await get_tenant_manager().get_current_tenant()


async def get_current_user() -> Optional[str]:
    """Get current user ID from context."""
    return await get_tenant_manager().get_current_user()


async def set_tenant_context(tenant_id: str, user_id: Optional[str] = None) -> TenantContext:
    """Set tenant context for current request."""
    manager = get_tenant_manager()
    context = await manager.create_context(tenant_id, user_id)
    
    # Setup request logging with tenant context
    setup_request_logging(
        request_id=StringUtils.generate_uuid(),
        tenant_id=tenant_id,
        user_id=user_id
    )
    
    return context


async def clear_tenant_context(tenant_id: str) -> None:
    """Clear tenant context."""
    manager = get_tenant_manager()
    await manager.clear_context(tenant_id)


# Decorator for tenant-aware functions
def require_tenant(func: Callable) -> Callable:
    """Decorator to require tenant context for function execution."""
    async def wrapper(*args, **kwargs):
        tenant_id = await get_current_tenant()
        if not tenant_id:
            raise TenantException("Tenant context required but not found")
        
        return await func(*args, **kwargs)
    
    return wrapper


# Context manager for tenant operations
class TenantContextScope:
    """Context manager for tenant operations."""
    
    def __init__(self, tenant_id: str, user_id: Optional[str] = None):
        """Initialize tenant context scope."""
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.context: Optional[TenantContext] = None
    
    async def __aenter__(self):
        """Enter tenant context."""
        self.context = await set_tenant_context(self.tenant_id, self.user_id)
        return self.context
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Exit tenant context."""
        await clear_tenant_context(self.tenant_id)


# Example usage and testing
if __name__ == "__main__":
    async def test_tenant_context():
        """Test tenant context functionality."""
        # Test tenant context creation
        async with TenantContextScope("tenant123", "user456") as context:
            print(f"Tenant context: {context.get_context_data()}")
            
            # Test quota management
            async with TenantQuotaManager("tenant123") as quota_mgr:
                quota_status = await quota_mgr.get_quota_status()
                print(f"Quota status: {quota_status}")
        
        # Test RLS helpers
        await RLSHelper.set_tenant_context("tenant123")
        current_tenant = await RLSHelper.get_current_tenant_from_db()
        print(f"Current tenant from DB: {current_tenant}")
        await RLSHelper.reset_tenant_context()
    
    # Run test
    asyncio.run(test_tenant_context())

"""
Audit Logging for Security and Compliance
Logs all data access attempts and authorization events for security monitoring
"""

from typing import Optional, Dict, Any
from datetime import datetime
from backend.libs.common.logging import get_logger, request_id_var, tenant_id_var, user_id_var

logger = get_logger(__name__)


def log_data_access(
    resource_type: str,
    resource_id: str,
    action: str,
    user_id: str,
    tenant_id: str,
    role: str,
    success: bool,
    reason: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None
) -> None:
    """
    Log data access attempt for audit trail.
    
    Args:
        resource_type: Type of resource (e.g., 'lead', 'user', 'chat')
        resource_id: ID of the resource accessed
        action: Action performed (e.g., 'view', 'edit', 'delete')
        user_id: User ID attempting access
        tenant_id: Tenant ID
        role: User role
        success: Whether access was granted
        reason: Reason for denial (if success=False)
        metadata: Additional metadata for the access attempt
    """
    audit_entry = {
        "event_type": "data_access",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "resource_type": resource_type,
        "resource_id": resource_id,
        "action": action,
        "user_id": user_id,
        "tenant_id": tenant_id,
        "role": role,
        "success": success,
        "request_id": request_id_var.get(),
    }
    
    if reason:
        audit_entry["reason"] = reason
    
    if metadata:
        audit_entry["metadata"] = metadata
    
    # Log at INFO level for successful access, WARNING for denied access
    log_level = logger.info if success else logger.warning
    log_level(
        f"Data access attempt: {action} {resource_type} {resource_id} "
        f"by user {user_id} (role: {role}, tenant: {tenant_id}) - "
        f"{'GRANTED' if success else 'DENIED'}" + (f" - {reason}" if reason else ""),
        extra={"audit": audit_entry}
    )


def log_authorization_check(
    permission: str,
    user_id: str,
    tenant_id: str,
    role: str,
    granted: bool,
    resource_id: Optional[str] = None
) -> None:
    """
    Log authorization check for audit trail.
    
    Args:
        permission: Permission being checked
        user_id: User ID
        tenant_id: Tenant ID
        role: User role
        granted: Whether permission was granted
        resource_id: Optional resource ID if permission is resource-specific
    """
    audit_entry = {
        "event_type": "authorization_check",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "permission": permission,
        "user_id": user_id,
        "tenant_id": tenant_id,
        "role": role,
        "granted": granted,
        "request_id": request_id_var.get(),
    }
    
    if resource_id:
        audit_entry["resource_id"] = resource_id
    
    # Log at INFO level for granted, WARNING for denied
    log_level = logger.info if granted else logger.warning
    log_level(
        f"Authorization check: {permission} "
        f"for user {user_id} (role: {role}, tenant: {tenant_id}) - "
        f"{'GRANTED' if granted else 'DENIED'}" +
        (f" (resource: {resource_id})" if resource_id else ""),
        extra={"audit": audit_entry}
    )


def log_role_based_access(
    route: str,
    user_id: str,
    tenant_id: str,
    role: str,
    allowed: bool,
    required_roles: Optional[list] = None
) -> None:
    """
    Log role-based route access attempt.
    
    Args:
        route: Route path being accessed
        user_id: User ID
        tenant_id: Tenant ID
        role: User role
        allowed: Whether access was allowed
        required_roles: List of required roles for the route
    """
    audit_entry = {
        "event_type": "route_access",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "route": route,
        "user_id": user_id,
        "tenant_id": tenant_id,
        "role": role,
        "allowed": allowed,
        "request_id": request_id_var.get(),
    }
    
    if required_roles:
        audit_entry["required_roles"] = required_roles
    
    # Log at INFO level for allowed, WARNING for denied
    log_level = logger.info if allowed else logger.warning
    log_level(
        f"Route access: {route} "
        f"by user {user_id} (role: {role}, tenant: {tenant_id}) - "
        f"{'ALLOWED' if allowed else 'DENIED'}" +
        (f" (required: {required_roles})" if required_roles else ""),
        extra={"audit": audit_entry}
    )


def log_tenant_isolation_violation(
    user_id: str,
    user_tenant_id: str,
    attempted_tenant_id: str,
    resource_type: str,
    resource_id: Optional[str] = None
) -> None:
    """
    Log tenant isolation violation attempt (security critical).
    
    Args:
        user_id: User ID attempting cross-tenant access
        user_tenant_id: User's actual tenant ID
        attempted_tenant_id: Tenant ID user attempted to access
        resource_type: Type of resource
        resource_id: Optional resource ID
    """
    audit_entry = {
        "event_type": "tenant_isolation_violation",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "user_id": user_id,
        "user_tenant_id": user_tenant_id,
        "attempted_tenant_id": attempted_tenant_id,
        "resource_type": resource_type,
        "request_id": request_id_var.get(),
        "severity": "HIGH"
    }
    
    if resource_id:
        audit_entry["resource_id"] = resource_id
    
    # Always log at ERROR level for security violations
    logger.error(
        f"SECURITY ALERT: Tenant isolation violation - "
        f"User {user_id} (tenant: {user_tenant_id}) attempted to access "
        f"{resource_type} {resource_id or ''} in tenant {attempted_tenant_id}",
        extra={"audit": audit_entry}
    )


"""
Data Access Control for Role-Based Data Filtering
Handles role-based data access control for leads, chats, and analytics
"""

from typing import List, Optional
from uuid import UUID
from backend.libs.db.connection import get_db_connection
from backend.libs.contracts.models.tenant import UserRole
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)


class DataAccessController:
    """
    Controller for role-based data access control.

    Tenant-wide visibility: SUPERADMIN, ADMIN, SALES_MANAGER, SUPPORT_MANAGER, ACCOUNTANT.
    Assigned-lead scope: SALES_USER, SUPPORT_USER (requires assigned_user linkage).
    """

    # Coarse helper used by legacy require_lead_access paths.
    # Canonical lead CRM visibility lives in lead_access (team / ping / won rules).
    _TENANT_WIDE_ROLES = frozenset(
        {
            UserRole.SUPERADMIN.name,
            UserRole.ADMIN.name,
            UserRole.SALES_MANAGER.name,
            UserRole.SUPPORT_MANAGER.name,
        }
    )
    _OWN_SCOPE_ROLES = frozenset({UserRole.SALES_USER.name, UserRole.SUPPORT_USER.name})
    
    async def get_accessible_lead_ids(
        self,
        user_id: str,
        role: str,
        tenant_id: str
    ) -> List[UUID]:
        """
        Get list of lead IDs that the user can access based on their role.
        
        Args:
            user_id: User UUID
            role: User role (from UserRole enum)
            tenant_id: Tenant identifier
        
        Returns:
            List of lead UUIDs that user can access
        """
        normalized_role = role.upper() if role else None
        
        if normalized_role in self._TENANT_WIDE_ROLES:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT id FROM leads
                        WHERE tenant_id = %s
                        """,
                        (tenant_id,)
                    )
                    rows = await cur.fetchall()
                    return [row["id"] for row in rows] if rows else []
        
        if normalized_role in self._OWN_SCOPE_ROLES:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT id FROM leads
                        WHERE tenant_id = %s 
                        AND assigned_user = %s
                        """,
                        (tenant_id, UUID(user_id))
                    )
                    rows = await cur.fetchall()
                    return [row["id"] for row in rows] if rows else []
        
        # Unknown role - return empty for security
        logger.warning(f"Unknown role for data access: {role} (user: {user_id})")
        return []
    
    async def get_accessible_user_ids(
        self,
        user_id: str,
        role: str,
        tenant_id: str
    ) -> List[UUID]:
        """
        Get list of user IDs that the user can view based on their role.
        
        Args:
            user_id: User UUID
            role: User role
            tenant_id: Tenant identifier
        
        Returns:
            List of user UUIDs that user can view
        """
        normalized_role = role.upper() if role else None
        
        if normalized_role in self._TENANT_WIDE_ROLES:
            async with get_db_connection(tenant_id) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT id FROM users
                        WHERE tenant_id = %s AND status = 'active'
                        """,
                        (tenant_id,)
                    )
                    rows = await cur.fetchall()
                    return [row["id"] for row in rows] if rows else []
        
        if normalized_role in self._OWN_SCOPE_ROLES:
            return [UUID(user_id)]
        
        # Unknown role - return empty for security
        logger.warning(f"Unknown role for user access: {role} (user: {user_id})")
        return []
    
    async def can_access_lead(
        self,
        lead_id: str,
        user_id: str,
        role: str,
        tenant_id: str
    ) -> bool:
        """
        Check if user can access a specific lead.
        
        Args:
            lead_id: Lead UUID to check
            role: User role
            user_id: User UUID
            tenant_id: Tenant identifier
        
        Returns:
            True if user can access the lead, False otherwise
        """
        accessible_lead_ids = await self.get_accessible_lead_ids(user_id, role, tenant_id)
        return UUID(lead_id) in accessible_lead_ids
    
    async def can_access_user(
        self,
        target_user_id: str,
        user_id: str,
        role: str,
        tenant_id: str
    ) -> bool:
        """
        Check if user can access/view a specific user.
        
        Args:
            target_user_id: Target user UUID to check
            user_id: Current user UUID
            role: Current user role
            tenant_id: Tenant identifier
        
        Returns:
            True if user can access the target user, False otherwise
        """
        accessible_user_ids = await self.get_accessible_user_ids(user_id, role, tenant_id)
        return UUID(target_user_id) in accessible_user_ids
    
    async def get_data_scope(
        self,
        user_id: str,
        role: str,
        tenant_id: str
    ) -> dict:
        """
        Get data scope information for a user.
        
        Returns a dictionary with:
        - accessible_lead_ids: List of lead IDs user can access
        - accessible_user_ids: List of user IDs user can view
        - scope_type: 'all', 'team', or 'own'
        
        Args:
            user_id: User UUID
            role: User role
            tenant_id: Tenant identifier
        
        Returns:
            Dictionary with data scope information
        """
        normalized_role = role.upper() if role else None
        
        accessible_lead_ids = await self.get_accessible_lead_ids(user_id, role, tenant_id)
        accessible_user_ids = await self.get_accessible_user_ids(user_id, role, tenant_id)
        
        # Determine scope type
        if normalized_role in self._TENANT_WIDE_ROLES:
            scope_type = 'all'
        else:
            scope_type = 'own'
        
        return {
            'accessible_lead_ids': accessible_lead_ids,
            'accessible_user_ids': accessible_user_ids,
            'scope_type': scope_type,
            'role': role,
            'user_id': user_id
        }
    
# Global instance
_data_access_controller: Optional[DataAccessController] = None


def get_data_access_controller() -> DataAccessController:
    """Get the global data access controller instance."""
    global _data_access_controller
    if _data_access_controller is None:
        _data_access_controller = DataAccessController()
    return _data_access_controller


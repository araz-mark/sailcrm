import sys
import os
import argparse
import asyncio
from datetime import datetime, timedelta

# Add backend to path
# We need to go up 3 levels from backend/scripts/prod to reach the project root
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, '..', '..', '..'))
sys.path.append(project_root)

# Check if we can import backend
try:
    from backend.libs.db.connection import get_db_connection
    from backend.libs.contracts.models.tenant import TenantStatus, SubscriptionPlan
except ImportError:
    # Try adding one more level if we are in d:\Projects\HU-Portal\backend\scripts\prod
    # and project root is d:\Projects\HU-Portal
    # The package is backend
    print("Could not import backend modules. Checking path...")
    print(f"Current Sys Path: {sys.path}")
    raise

async def update_subscription(tenant_id, days, plan_name):
    print(f"Updating subscription for tenant: {tenant_id}")
    
    expires_at = datetime.utcnow() + timedelta(days=days)
    
    try:
        # Pass tenant_id to get_db_connection to ensure we can connect contextually if needed,
        # though for this generic update we query by tenant_id explicitly.
        async with get_db_connection(tenant_id) as conn:
            # Check if tenant exists
            async with conn.cursor() as cur:
                await cur.execute("SELECT name FROM tenants WHERE tenant_id = %s", (tenant_id,))
                res = await cur.fetchone()
                if not res:
                    print(f"Error: Tenant {tenant_id} not found.")
                    return

                print(f"Tenant found: {res['name']}")
                
                update_fields = [
                    "expires_at = %s",
                    "updated_at = %s"
                ]
                params = [
                    expires_at,
                    datetime.utcnow()
                ]
                
                if plan_name:
                    valid_plans = [p.name for p in SubscriptionPlan]
                    if plan_name.upper() not in valid_plans:
                        print(f"Error: Invalid plan {plan_name}. Valid plans: {valid_plans}")
                        return
                    update_fields.append("plan = %s")
                    params.append(plan_name.upper()) 
                
                params.append(tenant_id)
                
                query = f"""
                    UPDATE tenant_subscriptions 
                    SET {", ".join(update_fields)}
                    WHERE tenant_id = %s
                """
                
                await conn.execute(query, tuple(params))
                
                # Subscription access is governed by tenants.status only
                await conn.execute(
                    """
                    UPDATE tenants 
                    SET status = %s, updated_at = %s 
                    WHERE tenant_id = %s
                    """,
                    (TenantStatus.ACTIVE.name, datetime.utcnow(), tenant_id)
                )
                
                await conn.commit()
                
        print(f"Success! Subscription updated.")
        print(f"New Expires At: {expires_at}")
        print(f"Tenant status set to ACTIVE.")
        if plan_name:
            print(f"Plan updated to: {plan_name.upper()}")
            
    except Exception as e:
        print(f"An error occurred: {str(e)}")
        # import traceback
        # traceback.print_exc()

def main():
    parser = argparse.ArgumentParser(description='Update Tenant Subscription')
    parser.add_argument('--tenant-id', required=True, help='Tenant ID')
    parser.add_argument('--days', type=int, default=30, help='Days to extend subscription (default: 30)')
    parser.add_argument('--plan', help='Update subscription plan (TRIAL, PREMIUM)')
    
    args = parser.parse_args()
    
    # Run async function
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        
    asyncio.run(update_subscription(args.tenant_id, args.days, args.plan))

if __name__ == "__main__":
    main()

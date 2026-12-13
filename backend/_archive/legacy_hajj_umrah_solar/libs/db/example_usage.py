"""
Example usage of database connection for Supabase.
This file demonstrates how to use the database connection in your microservices.
"""

import asyncio
from backend.libs.db.connection import (
    get_db_connection, 
    get_database_connection,
    check_database_health
)


async def example_database_usage():
    """Example of how to use the database connection."""
    
    # Example 1: Simple query without tenant context
    async with get_db_connection() as conn:
        result = await conn.fetchrow("SELECT NOW() as current_time")
        print(f"Current time: {result['current_time']}")
    
    # Example 2: Query with tenant context
    tenant_id = "tenant_123"
    async with get_db_connection(tenant_id) as conn:
        result = await conn.fetchrow("SELECT current_setting('app.current_tenant_id') as tenant_id")
        print(f"Current tenant: {result['tenant_id']}")
    
    # Example 3: Using the database connection manager directly
    db_conn = await get_database_connection()
    
    # Fetch one row
    user = await db_conn.fetch_one(
        "SELECT * FROM users WHERE id = %s",
        {"id": 1},
        tenant_id="tenant_123"
    )
    print(f"User: {user}")
    
    # Fetch multiple rows
    users = await db_conn.fetch_all(
        "SELECT * FROM users WHERE tenant_id = %s",
        {"tenant_id": "tenant_123"},
        tenant_id="tenant_123"
    )
    print(f"Users: {users}")
    
    # Execute query
    await db_conn.execute_query(
        "INSERT INTO users (name, email, tenant_id) VALUES (%s, %s, %s)",
        {"name": "John Doe", "email": "john@example.com", "tenant_id": "tenant_123"},
        tenant_id="tenant_123"
    )
    
    # Health check
    health = await check_database_health()
    print(f"Database health: {health}")


# Example for FastAPI usage
from fastapi import FastAPI, Depends
from backend.libs.db.connection import get_db

app = FastAPI()

@app.get("/users")
async def get_users(db = Depends(get_db)):
    """Example FastAPI endpoint using database dependency."""
    users = await db.fetch("SELECT * FROM users")
    return {"users": users}

@app.get("/users/{user_id}")
async def get_user(user_id: int, db = Depends(get_db)):
    """Example FastAPI endpoint with parameter."""
    user = await db.fetchrow("SELECT * FROM users WHERE id = %s", (user_id,))
    return {"user": user}

@app.get("/health")
async def health_check():
    """Health check endpoint."""
    health = await check_database_health()
    return health


if __name__ == "__main__":
    # Run the example
    asyncio.run(example_database_usage())

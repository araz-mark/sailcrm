"""
Script to drop the invoice_status enum type
Run this before running the migration
"""
import asyncio
import asyncpg
import os
from dotenv import load_dotenv

# Load environment
load_dotenv('../../.env.development')

async def drop_enum():
    """Drop the invoice_status enum type if it exists."""
    conn = await asyncpg.connect(os.getenv('DATABASE_URL'))
    try:
        await conn.execute('DROP TYPE IF EXISTS invoice_status CASCADE;')
        print("[OK] Dropped invoice_status enum type")
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(drop_enum())

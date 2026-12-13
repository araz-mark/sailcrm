#!/bin/bash

# Colors for output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

echo -e "${GREEN}🗄️  Running Database Migrations${NC}"

# Check if virtual environment exists
if [ ! -d "venv" ]; then
    echo -e "${RED}❌ Virtual environment not found. Please run ./setup.sh first${NC}"
    exit 1
fi

# Activate virtual environment
echo -e "${YELLOW}🔧 Activating virtual environment...${NC}"
source venv/bin/activate

# Check if .env file exists
if [ ! -f ".env" ]; then
    echo -e "${RED}❌ .env file not found. Please create one with your database credentials${NC}"
    exit 1
fi

# Change to db directory
cd libs/db

# Run migrations
echo -e "${YELLOW}📦 Running Alembic migrations...${NC}"

# Create initial migration if it doesn't exist
if [ ! -d "migrations/versions" ] || [ -z "$(ls -A migrations/versions)" ]; then
    echo -e "${YELLOW}📝 Creating initial migration...${NC}"
    alembic revision --autogenerate -m "Create initial tenant tables"
fi

# Apply migrations
echo -e "${YELLOW}⬆️  Applying migrations...${NC}"
alembic upgrade head

echo -e "${GREEN}✅ Migrations completed successfully!${NC}"

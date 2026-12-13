#!/bin/bash

# Colors for output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}🚀 Starting Hajj & Umrah Platform API Gateway${NC}"

# Check if virtual environment exists
if [ ! -d "venv" ]; then
    echo -e "${YELLOW}❌ Virtual environment not found. Please run ./setup.sh first${NC}"
    exit 1
fi

# Activate virtual environment
echo -e "${YELLOW}🔧 Activating virtual environment...${NC}"
source venv/bin/activate

# Check if .env file exists
if [ ! -f ".env" ]; then
    echo -e "${YELLOW}⚠️  .env file not found. Please create one with your database credentials${NC}"
    exit 1
fi

# Run the server
echo -e "${GREEN}🌐 Starting API Gateway server...${NC}"
python -m uvicorn api_gateway.src.main:app --reload --host 0.0.0.0 --port 8000

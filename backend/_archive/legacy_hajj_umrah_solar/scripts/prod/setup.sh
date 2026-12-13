#!/bin/bash

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}🚀 Setting up Hajj & Umrah Platform Backend${NC}"

# Check if Python 3.11+ is installed
python_version=$(python3 --version 2>&1 | awk '{print $2}' | cut -d. -f1,2)
required_version="3.11"

if [ "$(printf '%s\n' "$required_version" "$python_version" | sort -V | head -n1)" != "$required_version" ]; then
    echo -e "${RED}❌ Python 3.11+ is required. Current version: $python_version${NC}"
    exit 1
fi

echo -e "${GREEN}✅ Python version check passed: $python_version${NC}"

# Create virtual environment
echo -e "${YELLOW}📦 Creating virtual environment...${NC}"
python3 -m venv venv

# Activate virtual environment
echo -e "${YELLOW}🔧 Activating virtual environment...${NC}"
source venv/bin/activate

# Upgrade pip
echo -e "${YELLOW}⬆️  Upgrading pip...${NC}"
pip install --upgrade pip

# Install dependencies
echo -e "${YELLOW}📚 Installing dependencies...${NC}"
pip install -r requirements.txt

# Install development dependencies if requested
if [ "$1" = "--dev" ]; then
    echo -e "${YELLOW}🛠️  Installing development dependencies...${NC}"
    pip install -r requirements-dev.txt
fi

# Create .env file if it doesn't exist
if [ ! -f .env ]; then
    echo -e "${YELLOW}📝 Creating .env file...${NC}"
    cat > .env << EOF
# Database Configuration
DB_USER=your_db_user
DB_PASSWORD=your_db_password
DB_HOST=your_db_host
DB_PORT=6543
DB_DBNAME=postgres
DB_SERVICE_KEY=your_service_key
DB_JWT_TOKEN=your_jwt_token

# Application Configuration
APP_ENVIRONMENT=development
APP_DEBUG=true
APP_NAME="Hajj & Umrah Platform"

# Authentication
AUTH_JWT_SECRET_KEY=your-secret-key-change-in-production
AUTH_JWT_ALGORITHM=HS256
AUTH_JWT_ACCESS_TOKEN_EXPIRE_MINUTES=30

# Service Configuration
SERVICE_NAME=api_gateway
SERVICE_PORT=8000
SERVICE_HOST=0.0.0.0

# Observability
OBSERVABILITY_LOG_LEVEL=INFO
OBSERVABILITY_ENABLE_STRUCTURED_LOGGING=true
EOF
    echo -e "${GREEN}✅ Created .env file. Please update with your actual values.${NC}"
fi

echo -e "${GREEN}🎉 Backend setup completed successfully!${NC}"
echo -e "${YELLOW}📋 Next steps:${NC}"
echo "1. Update .env file with your database credentials"
echo "2. Run: source venv/bin/activate"
echo "3. Run: alembic upgrade head"
echo "4. Run: python -m uvicorn api_gateway.src.main:app --reload"

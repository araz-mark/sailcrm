# Backend api-gateway — Railway / container image.
# Build context must be the backend/ directory (Railway Root Directory = backend).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    SERVICE_MODULE=backend.api_gateway.src.main

WORKDIR /app

# libpq-dev is required for psycopg (PostgreSQL); ffmpeg for WhatsApp media conversion.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    curl \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY . /app/backend/

EXPOSE 8080

# Railway injects PORT at runtime — do not hardcode it.
CMD ["sh", "-c", "uvicorn ${SERVICE_MODULE}:app --host 0.0.0.0 --port ${PORT:-8080}"]

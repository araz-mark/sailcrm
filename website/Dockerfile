# Static marketing site.
#
# Build context is the REPOSITORY ROOT (see docker-compose.yml) because the page
# renderer is shared with the FastAPI CMS worker and therefore lives in
# backend/libs/sitebuild. The output of stage 1 is byte-identical to what is
# uploaded to cPanel/public_html.
#
#   docker compose build website
#   docker compose up -d website        # http://localhost:8080

FROM python:3.12-slim AS render
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /src
RUN pip install --no-cache-dir "jinja2==3.1.2"

COPY backend/__init__.py /src/backend/__init__.py
COPY backend/libs/__init__.py /src/backend/libs/__init__.py
COPY backend/libs/sitebuild /src/backend/libs/sitebuild
COPY backend/scripts/build_site.py /src/backend/scripts/build_site.py
# The booking documents are owned by the booking service so the API can
# validate answers against the same file; the renderer reads them from here.
COPY backend/services/booking/src/domain/booking.json /src/backend/services/booking/src/domain/booking.json
COPY backend/services/booking/src/domain/booking_form.json /src/backend/services/booking/src/domain/booking_form.json
COPY website /src/website

# Dev-only: point the rendered forms at the local API rather than the public
# host. Left empty for production builds, so site.json stays authoritative.
ARG SITE_API_BASE_URL=
ENV SITE_API_BASE_URL=${SITE_API_BASE_URL}

RUN python backend/scripts/build_site.py --source /src/website --out /out


FROM nginx:1.27-alpine
COPY website/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=render /out /usr/share/nginx/html
EXPOSE 80

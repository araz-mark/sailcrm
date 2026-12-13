# Frontend (CRM dashboard, crm.sial-accountants.co.uk) — PRODUCTION image.
# Stage 1 compiles the SPA with Vite, stage 2 serves the static output with
# nginx. No dev server, no HMR socket, no Vite host allowlist in production.
#
# Railway: Root Directory = /frontend, Builder = Dockerfile.
# Local dev: docker compose builds Dockerfile.dev instead (hot reload).
#
# VITE_* values are compiled into the bundle at build time, so they arrive as
# build arguments. The defaults are the live hosts on purpose: .env.production
# is gitignored and therefore never present in the Railway build context, and a
# missing VITE_API_BASE_URL must not silently ship the localhost fallback.
FROM node:24-alpine AS build

ARG VITE_API_BASE_URL=https://api.sial-accountants.co.uk/api/v1
ARG VITE_APP_NAME="Sial Accountants CRM"
ARG VITE_USE_MOCK_API=false
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_APP_NAME=${VITE_APP_NAME} \
    VITE_USE_MOCK_API=${VITE_USE_MOCK_API}

WORKDIR /app

# Dependencies first: this layer is cached until package.json / lockfile change.
# npm install (not npm ci) because the committed lockfile was generated on Windows
# and carries no linux optional binaries for rollup/esbuild.
COPY package.json package-lock.json ./
RUN npm install --no-audit --no-fund

COPY . .

# `tsc -b && vite build`: a type error fails the build, which is the gate we want.
RUN npm run build


FROM nginx:1.27-alpine

# Railway injects PORT, and the official entrypoint runs envsubst over
# /etc/nginx/templates/*.template at startup. 40-listen-port.sh then turns the
# template's __LISTEN__ placeholder into one listener per candidate port, so the
# container answers on Railway's target port whatever it is set to.
ENV PORT=8080

COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --chmod=755 docker-entrypoint.d/40-listen-port.sh /docker-entrypoint.d/40-listen-port.sh

COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 8080

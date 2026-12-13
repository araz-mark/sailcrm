# Frontend (CRM dashboard) — Vite dev server for docker-compose.
# Build context must be the frontend/ directory.
FROM node:24-alpine

ENV NODE_ENV=development \
    CHOKIDAR_USEPOLLING=1

WORKDIR /app

# Dependencies first: this layer is cached until package.json / lockfile change.
# npm install (not npm ci) because the committed lockfile was generated on Windows
# and carries no linux optional binaries for rollup/esbuild.
COPY package.json package-lock.json ./
RUN npm install --no-audit --no-fund

COPY . .

EXPOSE 5173

# --host is required inside a container, otherwise Vite binds to 127.0.0.1.
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173"]

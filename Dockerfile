FROM node:24-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/index.html frontend/vite.config.js ./
COPY frontend/src ./src
COPY frontend/public ./public
RUN npm run build

FROM python:3.13-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CATALOGUE_DATABASE_PATH=/data/catalogue.db \
    METAFORGE_SNAPSHOT_PATH=/data/provider-cache/metaforge-gta6.json
COPY backend/requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=frontend /build/dist ./frontend-dist
CMD ["sh", "-c", "exec python -m uvicorn app.main:create_production_app --factory --host 0.0.0.0 --port \"${PORT:-8000}\" --workers 1"]

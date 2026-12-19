# Stage 1: Build the beginner-friendly React Control Plane UI
FROM node:22-slim AS frontend-builder
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Production Python backend serving both API + static UI + scheduler
FROM python:3.12-slim AS runtime

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml ./
COPY src ./src
COPY .github ./.github
COPY --from=frontend-builder /ui/dist ./frontend/dist

RUN mkdir -p /app/data /app/.workspaces

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production \
    LOG_LEVEL=INFO \
    STATE_DB_PATH=/app/data/agent_state.db \
    REPORTS_DIR=/app/data/reports \
    WORKSPACE_DIR=/app/.workspaces

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/health/live || exit 1

CMD ["python", "-m", "src.production_backend", "--serve", "--host", "0.0.0.0", "--port", "8000"]

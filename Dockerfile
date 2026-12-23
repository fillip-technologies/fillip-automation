# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Frontend production build (React + Vite -> static assets)
# ---------------------------------------------------------------------------
FROM node:22-alpine AS frontend-build
WORKDIR /app/dashboard/frontend

COPY dashboard/frontend/package.json dashboard/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY dashboard/frontend/ ./
RUN npm run build

# ---------------------------------------------------------------------------
# Frontend runtime: nginx serving the production build and proxying /api
# ---------------------------------------------------------------------------
FROM nginx:1.27-alpine AS frontend
COPY dashboard/frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=frontend-build /app/dashboard/frontend/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -qO- http://127.0.0.1/healthz >/dev/null || exit 1
STOPSIGNAL SIGQUIT

# ---------------------------------------------------------------------------
# Shared Python backend image (core package + dashboard extras)
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS backend

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FILLIP_HOME=/app \
    PYTHONPATH=/app

WORKDIR /app

RUN groupadd --system --gid 10001 fillip \
    && useradd --system --uid 10001 --gid fillip --create-home --home-dir /home/fillip fillip \
    && mkdir -p /app/data /app/content/blogs \
    && chown -R fillip:fillip /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY dashboard/backend ./dashboard/backend
COPY scripts ./scripts

RUN pip install ".[dashboard]" \
    && chown -R fillip:fillip /app

USER fillip

# Default (standalone) container entrypoint remains the MCP server.
ENTRYPOINT ["fillip-blog-mcp"]

# ---------------------------------------------------------------------------
# Dashboard backend/API service (internal; proxied by the frontend nginx)
# ---------------------------------------------------------------------------
FROM backend AS dashboard
EXPOSE 8100
ENTRYPOINT ["python", "-m", "dashboard.backend.main"]

# ---------------------------------------------------------------------------
# Dedicated scheduler worker (the only process running the poll loop)
# ---------------------------------------------------------------------------
FROM backend AS scheduler
ENTRYPOINT ["python", "scripts/run_scheduler.py"]

# ---------------------------------------------------------------------------
# MCP Streamable HTTP server service
# ---------------------------------------------------------------------------
FROM backend AS mcp
EXPOSE 8000
ENTRYPOINT ["fillip-blog-mcp"]

# syntax=docker/dockerfile:1
#
# FinAlly — single-container image.
#   Stage 1 (node:20-slim)    builds the Next.js static export (frontend/out).
#   Stage 2 (python:3.12-slim) runs FastAPI via uvicorn and serves the export from /app/static.
#
#   docker build -t finally .
#   docker run -d --name finally -p 8000:8000 -v finally-data:/app/db --env-file .env finally

# ---------------------------------------------------------------------------
# Stage 1: frontend build
# ---------------------------------------------------------------------------
FROM node:20-slim AS frontend

WORKDIR /frontend
ENV NEXT_TELEMETRY_DISABLED=1

# Lockfiles first so `npm ci` is cached until dependencies change.
COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; \
    else npm install --no-audit --no-fund; fi

COPY frontend/ ./
RUN npm run build && test -f out/index.html

# ---------------------------------------------------------------------------
# Stage 2: runtime
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

# Pin uv's minor version for reproducible builds (bump deliberately).
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /usr/local/bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Dependencies first (cached until pyproject.toml / uv.lock change).
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project

# Application code, then install the project itself.
COPY backend/README.md ./
COPY backend/app ./app
RUN uv sync --frozen --no-dev

# Static frontend.
COPY --from=frontend /frontend/out /app/static

# Entrypoint: optionally trusts an extra CA bundle (FINALLY_EXTRA_CA_CERT), then execs CMD.
COPY --chmod=755 scripts/docker-entrypoint.sh /usr/local/bin/finally-entrypoint

# Unprivileged user. /app/db is created owned by that user so a fresh named
# volume mounted there inherits the ownership and SQLite can write to it.
RUN groupadd --gid 1000 finally \
    && useradd --uid 1000 --gid finally --home-dir /app --no-create-home --shell /usr/sbin/nologin finally \
    && mkdir -p /app/db \
    && chown -R finally:finally /app/db

ENV PATH="/app/.venv/bin:${PATH}" \
    FINALLY_DB_PATH=/app/db/finally.db \
    FINALLY_STATIC_DIR=/app/static

USER finally
VOLUME ["/app/db"]
EXPOSE 8000

# python:3.12-slim has no curl; use the stdlib.
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"]

ENTRYPOINT ["finally-entrypoint"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# ==============================================================================
# Stage 1: Build React 19 + Vite + Tailwind v4 Frontend
# ==============================================================================
FROM node:22-alpine AS frontend-builder

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build


# ==============================================================================
# Stage 2: Build Python 3.12 Runtime Env & Pre-bake ONNX / Tiktoken Weights
# ==============================================================================
FROM python:3.12-slim AS python-builder

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /uvx /usr/local/bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    FLASHRANK_CACHE_DIR=/app/.cache/flashrank \
    TIKTOKEN_CACHE_DIR=/app/.cache/tiktoken

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src/ ./src/
RUN uv sync --frozen --no-dev --no-editable

# Pre-bake FlashRank ONNX weights (~100MB) and tiktoken cl100k_base BPE table
# so runtime containers boot cold with zero HuggingFace/OpenAI asset downloads.
RUN /app/.venv/bin/python -c "from flashrank import Ranker; Ranker(model_name='ms-marco-MiniLM-L-12-v2', cache_dir='/app/.cache/flashrank', max_length=512)" && \
    /app/.venv/bin/python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"


# ==============================================================================
# Stage 3: Lean Non-Root Production Runtime (Google Cloud Run & Render Ready)
# ==============================================================================
FROM python:3.12-slim AS runtime

RUN groupadd -g 1000 appuser && \
    useradd -m -u 1000 -g 1000 appuser

WORKDIR /app

COPY --from=python-builder --chown=1000:1000 /app/.venv /app/.venv
COPY --from=python-builder --chown=1000:1000 /app/.cache /app/.cache
COPY --from=frontend-builder --chown=1000:1000 /build/frontend/dist /app/frontend/dist
COPY --chown=1000:1000 alembic.ini ./
COPY --chown=1000:1000 alembic/ ./alembic/
COPY --chown=1000:1000 scripts/ ./scripts/

RUN chmod +x /app/scripts/entrypoint.sh

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    APP_ENV=production \
    HOST=0.0.0.0 \
    PORT=8080 \
    SERVE_STATIC=true \
    STATIC_DIR=/app/frontend/dist \
    ALLOW_IFRAME_EMBEDDING=false \
    FLASHRANK_CACHE_DIR=/app/.cache/flashrank \
    TIKTOKEN_CACHE_DIR=/app/.cache/tiktoken \
    OTEL_SERVICE_NAME=chunk-me-api

USER 1000
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8080\")}/api/v1/health', timeout=4)"

ENTRYPOINT ["/app/scripts/entrypoint.sh"]

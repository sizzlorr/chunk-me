#!/usr/bin/env sh
set -eu

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    echo "[entrypoint] Running Alembic migrations..."
    alembic upgrade head
fi

if [ "${AUTO_SEED_DEMO:-false}" = "true" ]; then
    echo "[entrypoint] Ensuring demo documents are seeded..."
    python scripts/seed_demo.py
fi

echo "[entrypoint] Starting ChunkMe on ${HOST:-0.0.0.0}:${PORT:-7860}..."
exec uvicorn chunk_me.main:create_app \
    --factory \
    --host "${HOST:-0.0.0.0}" \
    --port "${PORT:-7860}" \
    --proxy-headers \
    --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16}"

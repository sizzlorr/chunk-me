← [Master Plan](../PLAN.md) · [Prev: M6](milestone-06-observability-evals.md) · [Next: M8](milestone-08-near-miss-eval-export.md)

# Milestone 7: Production Hardening & $0/mo Single-Container Deployment

### Goal & Scope
Package ChunkMe into a lean, secure, single-container deployment running at **$0/mo** on **Hugging Face Spaces (16GB RAM Docker Space)** or **Render free tier**, backed by **Neon Postgres (`pgvector`)** and **Upstash Redis (`rediss://`)**.

### File Tree
```text
chunk_me/
├── Dockerfile                       # Multi-stage: Node 22 build -> Python 3.12 uv + pre-baked FlashRank -> non-root UID 1000
├── .dockerignore
├── render.yaml                      # Optional Render Blueprint (free web service)
├── docs/
│   └── DEPLOYMENT.md                # Step-by-step Neon + Upstash + Langfuse Cloud + HF Spaces / Render setup
├── src/chunk_me/
│   ├── core/
│   │   ├── budget.py                # Redis daily global USD / request circuit-breaker
│   │   └── cleanup.py               # Background TTL cleanup for expired session documents & indexes
│   └── main.py                      # Serve built frontend static assets + SPA fallback when SERVE_STATIC=true
└── tests/unit/
    ├── test_budget.py               # Daily budget circuit-breaker enforcement (503/429 on cap)
    └── test_static_serving.py       # SPA fallback & API route priority
```

### Core Components & Hardening Tasks
1. **Multi-Stage `Dockerfile`**:
   - **Stage 1 (`node:22-alpine`)**: `npm ci && npm run build` -> produces `frontend/dist`.
   - **Stage 2 (`python:3.12-slim`)**: installs `uv`, copies `pyproject.toml` + `uv.lock`, runs `uv sync --frozen --no-dev --no-editable` (no `deepeval`, `pytest`, `ruff`, `mypy` in runtime image).
   - **Pre-bake FlashRank ONNX weights**: runs a one-line build step setting `FLASHRANK_CACHE_DIR=/app/.cache/flashrank` and instantiating `Ranker(model_name="ms-marco-MiniLM-L-12-v2")` so runtime needs zero HuggingFace/model downloads.
   - **Non-root UID 1000** (`USER appuser`, required by Hugging Face Spaces), `EXPOSE 7860`, entrypoint running `alembic upgrade head` + optional idempotent demo seed check + `uvicorn chunk_me.main:app --host 0.0.0.0 --port ${PORT:-7860}`.
2. **Production Guardrails**:
   - **Daily Budget Circuit-Breaker (`core/budget.py`)**: tracks daily cumulative Arena + Embedding estimated spend in Redis (`budget:daily:{YYYY-MM-DD}`) and blocks new LLM calls cleanly once `DAILY_BUDGET_USD_CAP` is hit.
   - **Session Upload TTL Cleanup (`core/cleanup.py`)**: periodic `asyncio` task (every 15 min) deleting expired user documents (`is_demo = FALSE AND expires_at < NOW()`), cascading chunks & indexes.
   - **Startup Env Validation**: in `app_env == "production"`, fail fast if `demo_passcode`, `jwt_secret_key` (non-default), `gemini_api_key`, `database_url`, or `redis_url` are missing/insecure.
   - **Static SPA Serving**: mount `/assets` and fallback non-`/api/*` routes to `index.html`; remove any `X-Frame-Options: DENY` header so HF Spaces iframe embedding works seamlessly.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest` -> 0 errors.
2. `docker build -t chunk-me:prod .` succeeds; image stays compact (target < ~750MB, zero PyTorch).
3. Local container test: `docker run -p 7860:7860 --env-file .env.prod chunk-me:prod` serves the React UI at `http://localhost:7860/`, passes `/api/v1/health` against Neon/Upstash (or local Postgres/Redis), authenticates with passcode, and streams an Arena query end-to-end.
4. Append final Milestone 7 entry to `DEV_LOG.md`.

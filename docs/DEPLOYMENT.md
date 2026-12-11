# ChunkMe Production Deployment Guide ($0/mo Stack)

ChunkMe is packaged as a single non-root container (`Dockerfile`) serving both the **FastAPI** backend and the compiled **React 19 + Vite** SPA, with **FlashRank ONNX** (`ms-marco-MiniLM-L-12-v2`) and `tiktoken` (`cl100k_base`) weights pre-baked into the image.

## Free-Tier Topology

```mermaid
flowchart LR
    User["Browser / HF Spaces Iframe"] -->|"HTTPS + Bearer JWT"| Container["ChunkMe Container (Port 7860, UID 1000)"]
    Container -->|"asyncpg / psycopg + SSL"| Neon["Neon Postgres (pgvector + LangGraph Checkpoints)"]
    Container -->|"rediss:// TLS"| Upstash["Upstash Redis (Embedding Cache + Rate Limits + Budget Cap)"]
    Container -->|"google-genai / OpenRouter"| LLMs["Gemini & OpenRouter APIs"]
    Container -.->|"OTel Async Spans (Optional)"| Langfuse["Langfuse Cloud"]
```

---

## 1. Provision External Managed Services ($0/mo)

### A. Neon Postgres (`pgvector`)
1. Create a Neon project and separate `dev` / `production` branches.
2. Enable `pgvector` (ChunkMe's initial Alembic migration also runs `CREATE EXTENSION IF NOT EXISTS vector`).
3. Copy the pooled connection string and normalize the driver prefix to **`postgresql+asyncpg://`** while keeping **`?sslmode=require`**:
   ```text
   DATABASE_URL=postgresql+asyncpg://<user>:<password>@<host>/<db>?sslmode=require
   ```
   - `Settings.checkpoint_database_url` automatically derives the `postgresql://...?sslmode=require` DSN required by LangGraph's `AsyncPostgresSaver`.

### B. Upstash Redis (TLS)
1. Create a free Redis database in Upstash.
2. Copy the TLS endpoint URL starting with **`rediss://`**:
   ```text
   REDIS_URL=rediss://default:<password>@<endpoint>.upstash.io:6379
   ```
   Upstash stores:
   - Gemini embedding cache (`emb:v1:...`)
   - Sliding-window rate limit sorted sets (`rl:...`)
   - Daily global USD budget circuit-breaker (`budget:daily:YYYY-MM-DD`)

### C. Langfuse Cloud (Optional Observability)
1. Create a Langfuse Cloud project and copy `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`.
2. Leave both unset to use ChunkMe's built-in typed no-op observability fallback.

---

## 2. Generate Strong Production Secrets

When `APP_ENV=production`, ChunkMe refuses to start unless these are explicitly set:
- `DATABASE_URL` (`postgresql+asyncpg://...`)
- `REDIS_URL` (`redis://...` or `rediss://...`)
- `DEMO_PASSCODE` (minimum 8 characters)
- `JWT_SECRET_KEY` (minimum 32 characters; generate via `python -c "import secrets; print(secrets.token_urlsafe(48))"`)
- `GEMINI_API_KEY`

Optional:
- `ADMIN_PASSCODE` (elevated session role)
- `OPENROUTER_API_KEY` (enables Claude, GPT-4o Mini, Llama 3.3, DeepSeek models in Arena)

---

## 3. Option A: Deploy on Hugging Face Spaces (16GB RAM Docker Space)

Hugging Face Spaces renders apps inside a cross-origin `<iframe>`. ChunkMe uses **Bearer JWT auth** (`Authorization: Bearer <token>`) and omits `X-Frame-Options: DENY` when `ALLOW_IFRAME_EMBEDDING=true`, so authentication and SSE streaming work reliably inside the Space iframe.

1. Create a new Space choosing **Docker** SDK (blank template).
2. Set your HF Space `README.md` YAML frontmatter:
   ```yaml
   ---
   title: ChunkMe Workbench
   emoji: 🧩
   colorFrom: cyan
   colorTo: indigo
   sdk: docker
   app_port: 7860
   ---
   ```
3. Push this repository (`Dockerfile`, `scripts/`, `alembic/`, `src/`, `frontend/`, `pyproject.toml`, `uv.lock`).
4. Under **Settings -> Variables and secrets**:
   - **Secrets:** `DATABASE_URL`, `REDIS_URL`, `DEMO_PASSCODE`, `JWT_SECRET_KEY`, `GEMINI_API_KEY`, and optionally `OPENROUTER_API_KEY`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`.
   - **Variables:**
     - `APP_ENV=production`
     - `SERVE_STATIC=true`
     - `ALLOW_IFRAME_EMBEDDING=true`
     - `AUTO_SEED_DEMO=true` (seeds the 3 read-only demo docs idempotently on boot)
     - `DAILY_BUDGET_USD_CAP=5.0`
5. Note: `CORS_ORIGINS` is optional when `SERVE_STATIC=true` because frontend assets and `/api/v1/*` are served from the same origin. Add your `https://<space>.hf.space` URL if calling from external origins.

---

## 4. Option B: Deploy on Render Free Tier (`render.yaml`)

1. Connect the repository in Render via **New -> Blueprint** using [render.yaml](../render.yaml).
2. Fill in the prompted `sync: false` environment secrets (`DATABASE_URL`, `REDIS_URL`, `DEMO_PASSCODE`, `JWT_SECRET_KEY`, `GEMINI_API_KEY`, etc.).
3. Render sets `PORT` dynamically; `scripts/entrypoint.sh` binds Uvicorn to `${PORT:-7860}` automatically and checks `/api/v1/health`.

---

## 5. Build & Smoke-Test Container Locally

```bash
# Build the multi-stage production image
docker build -t chunk-me:prod .

# Run locally against your configured Neon/Upstash or Docker Postgres/Redis env
docker run --rm -p 7860:7860 --env-file .env.prod chunk-me:prod
```

Then open `http://localhost:7860/` and verify:
- `GET /api/v1/health` returns `{"status": "ok", ...}`
- Passcode login returns a Bearer JWT and loads the 3 demo documents
- Uploading a file, approving a chunking strategy, and streaming an Arena comparison work end-to-end.

---

## 6. Production Guardrails Active by Default

| Guardrail | Mechanism | Default |
| :--- | :--- | :--- |
| **Daily AI Spend Cap** | `DailyBudgetTracker` (`budget:daily:YYYY-MM-DD` in Redis) blocks new uploads/indexing/Arena runs with `HTTP 503` + `Retry-After` | `$5.00 / UTC day` (`DAILY_BUDGET_USD_CAP`) |
| **Per-Session & IP Rate Limits** | Redis Lua sliding-window limiter (`SlidingWindowRateLimiter`) returning `HTTP 429` | `30 req / 60s` |
| **Session Upload TTL Cleanup** | `SessionCleanupWorker` purges expired non-demo docs (`ON DELETE CASCADE` to indexes, chunks, Arena runs) | Every `900s` (`SESSION_DOCUMENT_TTL_HOURS=24`) |
| **Non-Root Container** | Runs strictly as `UID 1000` (`appuser`) | Always active in `Dockerfile` |
| **Iframe-Safe Security Headers** | Sets `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`; omits `X-Frame-Options: DENY` when `ALLOW_IFRAME_EMBEDDING=true` | `ALLOW_IFRAME_EMBEDDING=true` |

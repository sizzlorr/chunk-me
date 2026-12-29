# ChunkMe Production Deployment Guide (Google Cloud Run + Serverless Stack)

ChunkMe is packaged as a single non-root container (`Dockerfile`) serving both the **FastAPI** backend and the compiled **React 19 + Vite** SPA on port `8080`, with **FlashRank ONNX** (`ms-marco-MiniLM-L-12-v2`) and `tiktoken` (`cl100k_base`) weights pre-baked into the image so cold starts need zero runtime model downloads.

## Production Topology

```mermaid
flowchart LR
    User["Browser"] -->|"HTTPS (Workbench + Public /results)"| CloudRun["Google Cloud Run (Port 8080, 1 GiB RAM, Scale-to-Zero)"]
    CloudRun -->|"asyncpg / psycopg + SSL"| Neon["Neon Postgres (pgvector + LangGraph Checkpoints)"]
    CloudRun -->|"rediss:// TLS"| Upstash["Upstash Redis (Embedding Cache + Rate Limits + Budget Cap)"]
    CloudRun -->|"google-genai / OpenRouter"| LLMs["Gemini & OpenRouter APIs"]
    CloudRun -.->|"OTel Async Spans (Optional)"| Langfuse["Langfuse Cloud"]
```

---

## 1. Provision External Managed Services ($0/mo)

### A. Neon Postgres (`pgvector`)
1. Create a Neon project and separate `dev` / `production` branches.
2. Enable `pgvector` (ChunkMe's initial Alembic migration also runs `CREATE EXTENSION IF NOT EXISTS vector`).
3. Copy the pooled connection string, normalize the driver prefix to **`postgresql+asyncpg://`**, and set **`?sslmode=verify-full`** (full TLS certificate and hostname verification):
   ```text
   DATABASE_URL=postgresql+asyncpg://<user>:<password>@<host>/<db>?sslmode=verify-full
   ```
   - `Settings.checkpoint_database_url` automatically derives the `postgresql://...?sslmode=verify-full` DSN required by LangGraph's `AsyncPostgresSaver`.

### B. Upstash Redis (TLS)
1. Create a free Redis database in Upstash.
2. Copy the TLS endpoint URL starting with **`rediss://`**:
   ```text
   REDIS_URL=rediss://default:<password>@<endpoint>.upstash.io:6379
   ```
   Upstash stores:
   - Embedding vector cache (`emb:v1:...`)
   - Sliding-window rate limit sorted sets (`rl:...`)
   - Daily global USD budget circuit-breaker (`budget:daily:YYYY-MM-DD`)

### C. Langfuse Cloud (Optional Observability)
1. Create a Langfuse Cloud project and copy `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`.
2. Leave both unset to use ChunkMe's built-in typed no-op observability fallback.

---

## 2. Generate Strong Production Secrets

When `APP_ENV=production`, ChunkMe refuses to start unless these are explicitly set and meet TLS/strength invariants:
- `DATABASE_URL` (`postgresql+asyncpg://...` with `sslmode` in `require`, `verify-ca`, or `verify-full`)
- `REDIS_URL` (`rediss://...` TLS required)
- `DEMO_PASSCODE` (minimum 8 characters)
- `JWT_SECRET_KEY` (minimum 32 characters; generate via `python -c "import secrets; print(secrets.token_urlsafe(48))"`)
- `GEMINI_API_KEY`

Optional:
- `ADMIN_PASSCODE` (elevated session role — persistent uploads without 24h TTL and public report/preset publishing; minimum **12 characters** when set in production, issued shorter JWTs via `ADMIN_JWT_TTL_HOURS=4`)
- `OPENROUTER_API_KEY` (enables Claude Haiku 5.5, GPT-4.1 Mini, GPT-5 Mini, DeepSeek V4.1/V3.2, Qwen 3.7 Flash, GLM 5.3 Flash & OpenRouter embeddings)
- `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`

---

## 3. Option A (Recommended): Deploy on Google Cloud Run (Free Tier Eligible)

Google Cloud Run gives `1 GiB+` RAM (comfortable headroom for PyMuPDF + FlashRank ONNX), scale-to-zero (`--min-instances=0`), and generous monthly free-tier compute/requests in Tier-1 US regions (`us-central1`, `us-east1`, `us-west1`).

### 3.1 Enable Required GCP APIs
```bash
gcloud auth login
gcloud config set project YOUR_GCP_PROJECT_ID

gcloud services enable \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  secretmanager.googleapis.com
```

### 3.2 Store Secrets in Secret Manager
Create each secret once (or update with `gcloud secrets versions add`):
```bash
printf '%s' 'postgresql+asyncpg://USER:PASS@HOST/DB?sslmode=verify-full' | gcloud secrets create chunkme-database-url --data-file=-
printf '%s' 'rediss://default:PASS@HOST.upstash.io:6379' | gcloud secrets create chunkme-redis-url --data-file=-
printf '%s' 'your-strong-demo-passcode' | gcloud secrets create chunkme-demo-passcode --data-file=-
printf '%s' 'your-strong-admin-passcode' | gcloud secrets create chunkme-admin-passcode --data-file=-
printf '%s' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" | gcloud secrets create chunkme-jwt-secret --data-file=-
printf '%s' 'AIza...' | gcloud secrets create chunkme-gemini-key --data-file=-
printf '%s' 'sk-or-v1-...' | gcloud secrets create chunkme-openrouter-key --data-file=-
```

> Ensure the Cloud Run runtime service account (`<PROJECT_NUMBER>-compute@developer.gserviceaccount.com` by default) has `roles/secretmanager.secretAccessor` on those secrets.

### 3.3 Deploy Directly from Source
Make sure `frontend/public/data/results.json` is present before deploying so `/results` and `/data/results.json` are bundled into `/app/frontend/dist`:

```bash
gcloud run deploy chunk-me \
  --source . \
  --region us-central1 \
  --allow-unauthenticated \
  --port 8080 \
  --memory 1Gi \
  --cpu 1 \
  --min-instances 0 \
  --max-instances 1 \
  --timeout 300 \
  --set-env-vars "APP_ENV=production,SERVE_STATIC=true,ALLOW_IFRAME_EMBEDDING=false,RUN_MIGRATIONS=true,AUTO_SEED_DEMO=true,DAILY_BUDGET_USD_CAP=5.0,PUBLIC_BASE_URL=https://YOUR_SERVICE_DOMAIN,ALLOWED_PUBLIC_HOSTS=YOUR_SERVICE_DOMAIN,OTEL_SERVICE_NAME=chunk-me-api,LANGFUSE_HOST=https://cloud.langfuse.com" \
  --set-secrets "DATABASE_URL=chunkme-database-url:latest,REDIS_URL=chunkme-redis-url:latest,DEMO_PASSCODE=chunkme-demo-passcode:latest,ADMIN_PASSCODE=chunkme-admin-passcode:latest,JWT_SECRET_KEY=chunkme-jwt-secret:latest,GEMINI_API_KEY=chunkme-gemini-key:latest,OPENROUTER_API_KEY=chunkme-openrouter-key:latest"
```

- **Why `--max-instances 1`?** Background indexing (`IndexingService`) runs in-process via `asyncio.create_task`, while the UI polls `GET /api/v1/indexes/{id}` every 2 seconds. Keeping `max-instances=1` avoids status drift across instances on the free tier.
- **Faster Cold Starts After First Boot:** Once your initial deploy finishes Alembic migrations and seeds the 3 demo documents into Neon Postgres, switch `AUTO_SEED_DEMO=false`, `RUN_MIGRATIONS=false` (between schema changes), and `FLASHRANK_PREWARM=false` (so FlashRank ONNX weights load lazily on first retrieval rather than blocking cold starts) to shave seconds off scale-to-zero boot times:
  ```bash
  gcloud run services update chunk-me --region us-central1 \
    --update-env-vars "RUN_MIGRATIONS=false,AUTO_SEED_DEMO=false,FLASHRANK_PREWARM=false"
  ```
- **Optional Zero-Cost Keep-Warm Ping:** If you want `/results` to stay warm without paying for `--min-instances 1`, point Cloud Scheduler or an uptime monitor (every ~10 min) at **`GET /livez`** or **`GET /robots.txt`** instead of `/api/v1/health`. Both respond from memory without waking Neon Postgres or hitting Upstash Redis. Note that keeping a container warm also keeps `SessionCleanupWorker` running in the background: it defaults to `SESSION_CLEANUP_INTERVAL_SECONDS=21600` (6 hours, ~3 CU-h/month on Neon Free) and can be raised (e.g. `86400`) or disabled (`SESSION_CLEANUP_ENABLED=false`) if desired.
- **Verify Live URLs:**
  - `https://<your-service>.run.app/results` — public interactive benchmark showcase & saved reports directory (no passcode needed for public reports)
  - `https://<your-service>.run.app/results/<id-or-slug>` — persisted benchmark report analytics page
  - `https://<your-service>.run.app/` — full ChunkMe Workbench (Passcode Gate)
  - `https://<your-service>.run.app/livez` — dependency-free process liveness probe
  - `https://<your-service>.run.app/api/v1/health` — cached JSON readiness check (Postgres + Redis)

---

## 4. Option B: Deploy on Render Free Tier (`render.yaml`)

1. Connect the repository in Render via **New -> Blueprint** using [render.yaml](../render.yaml).
2. Fill in the prompted `sync: false` environment secrets (`DATABASE_URL`, `REDIS_URL`, `DEMO_PASSCODE`, `JWT_SECRET_KEY`, `GEMINI_API_KEY`, etc.).
3. Render sets `PORT` dynamically; `scripts/entrypoint.sh` binds Uvicorn to `${PORT:-8080}` automatically and checks `/livez`.
4. Note: Render Free Tier provides 512 MB RAM; if memory gets tight with large PDFs, set `FLASHRANK_PREWARM=false` so ONNX weights load lazily on first rerank.

---

## 5. Build & Smoke-Test Container Locally

```bash
# Build the multi-stage production image
docker build -t chunk-me:prod .

# Run locally against your configured Neon/Upstash or Docker Postgres/Redis env
docker run --rm -p 8080:8080 --env-file .env.prod chunk-me:prod
```

Then open:
- `http://localhost:8080/results` — verify the public interactive benchmark report loads cleanly without auth
- `http://localhost:8080/` — verify passcode login loads the 3 demo documents, Profiler HITL approval, and Arena SSE streaming
- `GET http://localhost:8080/api/v1/health` — returns `{"status": "ok", ...}`

---

## 6. Production Guardrails Active by Default

| Guardrail | Mechanism | Default |
| :--- | :--- | :--- |
| **Daily AI Spend Cap** | `DailyBudgetTracker` (`budget:daily:YYYY-MM-DD` in Redis) blocks new uploads/indexing/Arena runs with `HTTP 503` + `Retry-After` | `$5.00 / UTC day` (`DAILY_BUDGET_USD_CAP`) |
| **Per-Session & IP Rate Limits** | Redis Lua sliding-window limiter (`SlidingWindowRateLimiter`) returning `HTTP 429` | `30 req / 60s` (`RATE_LIMIT_REQUESTS_PER_MINUTE`) |
| **Session & Report TTL / Caps** | Background cleanup loop removes expired guest documents and private reports; per-session caps limit demo storage growth | `SESSION_CLEANUP_INTERVAL_SECONDS=21600`, `STALE_INDEX_TIMEOUT_SECONDS=900`, `SESSION_DOCUMENT_TTL_HOURS=24`, `PRIVATE_REPORT_TTL_DAYS=30`, `MAX_DEMO_SESSION_DOCUMENTS=5`, `MAX_DEMO_SESSION_REPORTS=10` |
| **HTTP Security Headers** | Defense-in-depth middleware sets `Content-Security-Policy` (conditional `frame-ancestors`), `Permissions-Policy`, and production `Strict-Transport-Security` | Enabled (`ALLOW_IFRAME_EMBEDDING=false` in prod) |
| **Health Probe Caching & Sanitization** | `GET /api/v1/health` caches dependency checks under an `asyncio.Lock` and sanitizes internal error details in production; `GET /livez` avoids DB/Redis entirely | `HEALTH_CACHE_TTL_SECONDS=5` |
| **Short-Lived Admin JWTs** | Production requires `ADMIN_PASSCODE` length `>= 12` when set and issues shorter admin tokens than demo tokens | `ADMIN_JWT_TTL_HOURS=4` vs `JWT_TTL_HOURS=24` |

# DEV_LOG — ChunkMe Engineering Journal

---

## Milestone 1: Project Skeleton, Tooling, Auth & Async FastAPI Foundation

### 1. Milestone Goal & Architecture Decisions
- **Goal:** Establish the async Python 3.12+ FastAPI foundation, strict quality gates (`ruff`, `mypy --strict`, `pytest`), local Docker Compose infrastructure (`pgvector` + `redis` + optional `--profile observability` Langfuse), Neon/Upstash-compatible connection lifecycles, passcode-gated Bearer JWT auth, Redis sliding-window rate limiting, and a multiplexed `asyncio.TaskGroup` SSE proof-of-concept.
- **Passcode Gate + Bearer JWT over Cookies:** Hugging Face Spaces embeds apps inside cross-origin iframes where third-party cookies are blocked by modern browsers. Issuing a stateless HS256 Bearer JWT from `POST /api/v1/auth/login` (and omitting `X-Frame-Options: DENY` when `ALLOW_IFRAME_EMBEDDING=true`) guarantees auth works reliably inside HF Spaces iframes as well as local dev.
- **Neon & Upstash Serverless Readiness Built-In Early:**
  - `asyncpg` rejects `sslmode=require` and `channel_binding=require` in the DSN query string, whereas `psycopg` (required later by LangGraph's `AsyncPostgresSaver`) expects `sslmode=require` on `postgresql://` DSNs. `Settings.checkpoint_database_url` + `prepare_asyncpg_engine_args()` bridge both drivers cleanly from a single `DATABASE_URL` env var, while `pool_pre_ping=True` and `pool_recycle=300` handle Neon scale-to-zero idle disconnects.
  - Redis configuration accepts both `redis://` and Upstash TLS `rediss://` URLs.
- **Lightweight Local Compose (`--profile observability`):** Default `docker compose up -d` starts only `postgres` (`pgvector/pgvector:pg16`) and `redis` (`redis:7-alpine`) so local development stays lean (~250MB RAM), while Langfuse Cloud is the default observability target and local Langfuse v2 remains opt-in via `--profile observability`.

### 2. Key Files & Code Walkthrough
- `../pyproject.toml`, `.gitignore`, `.env.example`, `docker-compose.yml`: Package dependencies via `uv`, strict `ruff` + `mypy --strict` + `pytest-asyncio` settings, safe GitHub exclusions (`.env`, `.venv/`, caches, `.idea/`, future `frontend/` build artifacts), and Docker services.
- `../src/chunk_me/core/config.py`: `Settings(BaseSettings)` validating `postgresql+asyncpg://` and `redis://` / `rediss://` schemes, enforcing production secret hygiene, and deriving `checkpoint_database_url`.
- `../src/chunk_me/core/logging.py`: `structlog` setup binding `request_id`, `method`, and `path` via `contextvars`, rendering colored console logs in development and JSON logs in production/test.
- `../src/chunk_me/core/database.py` & `src/chunk_me/core/redis.py`: `AsyncEngine` / `async_sessionmaker` and `redis.asyncio` lifecycles plus bounded-timeout health checks (`SELECT 1` and `PING`).
- `../src/chunk_me/core/security.py`: Constant-time passcode check (`hmac.compare_digest`), HS256 Bearer JWT creation/validation (`PyJWT`), and `get_current_session` dependency.
- `../src/chunk_me/core/rate_limit.py`: Atomic Redis Lua sorted-set sliding-window limiter (`SlidingWindowRateLimiter`) with per-IP (`auth_login`) and per-session (`sse_demo`) FastAPI dependencies propagating `X-RateLimit-*` headers through `request.state` middleware (so headers attach cleanly even on `StreamingResponse` routes).
- `src/chunk_me/api/v1/{health,auth,sse_demo,router}.py` & `../src/chunk_me/main.py`: FastAPI app factory with async `lifespan`, concurrent `/api/v1/health` probe, `/api/v1/auth/login` + `/api/v1/auth/me`, and `/api/v1/sse/demo` streaming interleaved Side A / Side B chunks via `asyncio.TaskGroup` + bounded `asyncio.Queue` with per-side error isolation.

### 3. Python / AI Engineering Concepts Applied
- **Structured Concurrency (`asyncio.TaskGroup` + `asyncio.Queue`):** Used in both `/api/v1/health` (concurrent DB + Redis probes) and `/api/v1/sse/demo` (concurrent producers with local `try/except` so a failure in Side A emits an `error` SSE event without cancelling Side B).
- **Atomic Redis Rate Limiting (Lua Script):** Eliminates race conditions between `ZCARD` and `ZADD` in sliding-window counters using a single server-side Lua round-trip.
- **Pydantic v2 Validation & `SecretStr`:** Enforces fail-fast startup validation on DSN schemes and production secrets without touching `os.environ` directly.
- **Strict Static Typing (`mypy --strict`):** Handled `redis-py` union return types (`Awaitable[T] | T`) cleanly with runtime `inspect.isawaitable(...)` narrowing and zero `# type: ignore` suppressions.

### 4. Verification Steps
```bash
# Static analysis & formatting
uv run ruff check .
uv run ruff format --check .
uv run mypy .

# Offline unit test suite (18 tests)
uv run pytest

# Local Docker Compose smoke test (optional manual verification)
cp .env.example .env
docker compose up -d
uv run uvicorn chunk_me.main:app --reload
curl -s http://localhost:8000/api/v1/health | python3 -m json.tool
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"passcode":"chunkme-demo"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
curl -N -H "Authorization: Bearer $TOKEN" "http://localhost:8000/api/v1/sse/demo?chunks=3&delay_ms=100"
```

### 5. Agent's Critical Reflection & Trade-offs
- **In-Memory Fakes in Milestone 1 Tests:** `../tests/conftest.py` uses `FakeRedis` (implementing the sliding-window ZSET semantics in Python) and `FakeAsyncEngine` so `uv run pytest` runs in ~70ms without Docker. The trade-off is that real Redis Lua execution and `asyncpg` SSL handshakes are only verified against live Postgres/Redis containers (planned for integration tests in Milestones 2–3).
- **Stateless JWT Revocation Trade-off:** Because Bearer JWTs are stateless (`exp = 24h`) and there is no `users` or `revoked_tokens` table, leaking a session token cannot be individually revoked before expiry; rotating `JWT_SECRET_KEY` or `DEMO_PASSCODE` invalidates active/new sessions instead.
- **Rate-Limit Bypass on Fake Headers:** `_client_ip_from_request` trusts the first hop of `X-Forwarded-For` so rate limiting distinguishes visitors behind HF Spaces / Render proxies, which assumes a trusted reverse proxy in production rather than direct unproxied internet exposure.
- **Rate Limiter Failure Mode:** If Redis goes down, `SlidingWindowRateLimiter.check()` raises and fails closed (`500`) on rate-limited endpoints rather than silently allowing unbounded LLM traffic — intentional for protecting API credits on a `$0/mo` deployment, though less resilient for non-LLM routes if Redis blips.

### 6. Future Improvements
- **Real Redis / Postgres Integration Fixture:** Add an opt-in or Testcontainers/Docker-backed integration test verifying the exact Lua script against real Redis and `SELECT 1` against `pgvector/pgvector:pg16`.
- **Trusted Proxy Middleware:** Restrict `X-Forwarded-For` parsing via configured trusted proxy CIDRs (e.g., Uvicorn `--proxy-headers` / Starlette middleware) instead of trusting raw client headers unconditionally.
- **Degraded-Mode Rate Limiter Circuit Breaker:** Add a bounded in-memory fallback token bucket for non-expensive endpoints if Redis experiences transient Upstash network blips, while keeping strict Redis enforcement on Arena/Indexing endpoints.

---

## Milestone 2: Polymorphic Chunking Engine, DB Schema & Async Ingestion Pipeline

### 1. Milestone Goal & Architecture Decisions
- **Goal:** Establish the PostgreSQL + `pgvector` schema and async Alembic migration pipeline, Pydantic v2 polymorphic chunking configurations, document parser (`.pdf`, `.md`, `.txt`), Redis-cached batched Gemini embedding service (`gemini-embedding-001` at 768 dims), all four chunking strategies, and the idempotent async background indexing service.
- **Partial HNSW Index (`WHERE embedding IS NOT NULL`):** In `parent_child` chunking, coarse parent chunks are stored alongside child chunks in `chunks` (`chunk_level='parent'`, `embedding=NULL`) so Milestone 3 can hydrate full parent context via `parent_chunk_id`. Indexing `chunks.embedding` with a partial HNSW index (`postgresql_where=text("embedding IS NOT NULL")`) keeps unembedded parent rows out of the vector graph.
- **Canonical Strategy Keying `(document_id, config_hash)`:** `compute_config_hash()` hashes canonical sorted JSON across the `ChunkingConfig` discriminated union so identical strategy configurations reuse existing `ready` indexes without re-chunking or re-embedding, while `failed` indexes clean up partial chunks and reset cleanly on retry.
- **Offloaded PDF Parsing (`pymupdf4llm` + `asyncio.to_thread`):** Digital PDFs are converted to per-page Markdown via `pymupdf4llm.to_markdown(..., page_chunks=True, use_ocr=False)` inside `asyncio.to_thread` so the FastAPI event loop never blocks; scanned/image-only PDFs fail fast with `422` (`ScannedPdfNotSupportedError`).
- **Typed Adapter Boundaries for `mypy --strict`:** Only `pymupdf4llm` lacks `py.typed` stubs and receives a targeted `[[tool.mypy.overrides]]` entry in `pyproject.toml`; all `src/chunk_me/` and `alembic/` code remains under strict typing.

### 2. Key Files & Code Walkthrough
- `pyproject.toml`, `src/chunk_me/core/config.py`, `.env.example`: Added `pymupdf`, `pymupdf4llm`, `tiktoken`, `google-genai`, `tenacity`, and `numpy`, plus typed upload limit and embedding batching/concurrency/TTL settings.
- `src/chunk_me/db/{base.py,models.py,__init__.py}` & `alembic/{env.py,script.py.mako,versions/0001_initial_schema.py}`: Defined SQLAlchemy 2.0 ORM models (`Document`, `DocumentIndex`, `Chunk`, `ArenaRun`) with `Vector(768)`, persisted `GENERATED ALWAYS AS (to_tsvector('english', content)) STORED` `tsv`, partial HNSW + GIN indexes, and async Alembic runner using `prepare_asyncpg_engine_args()` for both local and Neon Postgres.
- `src/chunk_me/schemas/{chunking.py,documents.py,__init__.py}`: Implemented `ChunkingConfig` discriminated union (`RecursiveConfig`, `ParentChildConfig`, `SemanticConfig`, `MarkdownConfig`), `compute_config_hash()`, `PageSpan`, `ParseResult`, `IndexJobStatus`, and `DocumentSummary`.
- `src/chunk_me/services/parser.py`: Validates file extension (`.pdf`/`.md`/`.txt`), byte size (`<= 10 MB`), UTF-8 decoding, and PDF text extraction with exact character-offset `PageSpan` tracking.
- `src/chunk_me/services/embeddings.py`: `GeminiEmbeddingService` checking Redis (`mget`) by `emb:v1:{model}:{dimensions}:{task_type}:{sha256(text)}`, deduplicating misses, batching calls under `asyncio.Semaphore` + `asyncio.timeout` + `tenacity` exponential jitter retries, and pipelining cache writes with TTL.
- `src/chunk_me/services/chunkers/{base.py,recursive.py,parent_child.py,semantic.py,markdown.py,factory.py}`: Token-counted (`cl100k_base`) recursive splitter with hard token-slice fallback, two-tier parent-child splitter preserving document offsets, `numpy` cosine-distance quantile semantic splitter with `min_chunk_size` merging, fence-aware Markdown ATX header splitter with hierarchical `section_path`, and `match`-based factory.
- `src/chunk_me/services/indexing.py`: `IndexingService` managing `(document_id, config_hash)` idempotency, parent-first insertion + UUID resolution, per-batch embedding progress commits (`embedded_chunks / total_chunks`), failure state persistence, and tracked background tasks.
- `tests/unit/{test_chunking_schemas.py,test_chunkers.py,test_parser.py,test_embeddings.py}` & `tests/integration/test_indexing_db.py`: Unit tests for schemas, splitters, parser, and embedding cache/semaphore/retries, plus live Postgres+`pgvector` integration tests.

### 3. Python / AI Engineering Concepts Applied
- **Pydantic v2 Discriminated Unions & Canonical Hashing:** `Annotated[... | ..., Field(discriminator="strategy")]` with `model_validator(mode="after")` and `extra="forbid"` validates polymorphic configs cleanly before hashing.
- **SQLAlchemy 2.0 `Computed` & Partial HNSW Indexes:** Persisted PostgreSQL `TSVECTOR` generation and partial HNSW (`vector_cosine_ops` `WHERE embedding IS NOT NULL`) unify hybrid dense/sparse storage in one table.
- **Bounded Async Concurrency & Resilience:** `asyncio.Semaphore`, `asyncio.timeout`, `tenacity.AsyncRetrying`, and `asyncio.to_thread` protect both the event loop and external Gemini quotas.
- **Two-Phase Parent-Child Persistence:** Inserting `parent` chunks first and flushing inside the transaction yields database UUIDs for child `parent_chunk_id` foreign keys without storing redundant parent vectors.

### 4. Verification Steps
```bash
# Apply Alembic initial schema to configured Postgres + pgvector (Neon dev or local Docker)
uv run alembic upgrade head

# Static analysis, formatting, and strict typing
uv run ruff check .
uv run ruff format --check .
uv run mypy .

# Full test suite (46 tests: unit + live Postgres+pgvector integration tests)
uv run pytest -v
```

### 5. Agent's Critical Reflection & Trade-offs
- **Module-Level `app = create_app()` in `src/chunk_me/main.py`:** Importing `chunk_me.main` eagerly initializes `Settings()`, which meant unit test modules importing `create_app` at collection time read `.env` on disk before fixtures ran. Decoupling `src/chunk_me/__init__.py` prevented `alembic` from triggering eager app creation, while moving `create_app()` behind a Uvicorn factory or lazy ASGI entrypoint remains a clean follow-up.
- **Batch-Level Commits in `IndexingService`:** Committing `DocumentIndex.embedded_chunks` after each embedding batch enables live UI progress polling in Milestone 4, at the cost of extra DB round-trips per batch; if an error occurs mid-way, partially inserted chunks are cleaned up on the next retry via `get_or_create_index()`.
- **Offline Fakes vs. Live Gemini API:** Unit and DB integration tests inject deterministic/fake embedding functions so `uv run pytest` stays offline, fast, and free of API spend; live Gemini embedding calls will be exercised end-to-end when demo seeding and live evals run in Milestones 4 and 6.

### 6. Future Improvements
- **Lazy FastAPI App Factory (`--factory`):** Serve `chunk_me.main:create_app` with Uvicorn's `--factory` flag so module imports never read `.env` or instantiate settings prematurely.
- **Chunk Batch Copy / `pgvector` Bulk Tuning:** Switch high-volume chunk inserts to async `COPY` or larger tuned batches if multi-hundred-page PDFs are supported beyond the current ~10 MB limit.
- **Distributed Worker Queue:** Move `start_background_indexing` from in-process `asyncio.create_task` to an external worker (e.g., ARQ / Redis Streams) if ChunkMe scales beyond a single container instance.

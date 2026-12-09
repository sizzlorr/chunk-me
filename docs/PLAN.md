# IMPLEMENTATION PLAN: ChunkMe — All Milestones (1–7)

This document is the authoritative, milestone-by-milestone technical blueprint for **ChunkMe**, aligned with [SPEC.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/docs/SPEC.md) and [AGENTS.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/AGENTS.md).

**Working Rule:** Execute strictly **one Milestone at a time**. At the end of each Milestone, run all quality gates (`ruff`, `mypy --strict`, `pytest`), append an entry to `DEV_LOG.md`, and wait for developer review before starting the next Milestone.

---

## 0. Architecture Overview & Cross-Cutting Contracts

### 0.1 Repository Layout
The Python backend lives at the repository root (matching the existing `pyproject.toml` using `uv_build` and `src/chunk_me/`), and the React SPA is added under `frontend/` starting in Milestone 4:

```text
chunk_me/
├── .env.example
├── .gitignore                    # Created in Milestone 1 (secrets, venvs, caches, IDE, Node/ONNX artifacts)
├── .python-version               # 3.12
├── AGENTS.md
├── DEV_LOG.md                    # Created in Milestone 1, updated after every milestone
├── Dockerfile                    # Created in Milestone 7 (multi-stage single container)
├── docker-compose.yml            # Postgres+pgvector, Redis, optional --profile observability Langfuse
├── pyproject.toml                # uv_build, ruff, mypy --strict, pytest-asyncio
├── uv.lock
├── alembic.ini                   # Created in Milestone 2
├── alembic/                      # Created in Milestone 2
├── docs/
│   ├── SPEC.md
│   └── PLAN.md
├── scripts/
│   └── seed_demo.py              # Created in Milestone 4 (pre-seeded read-only demo docs)
├── src/
│   └── chunk_me/
│       ├── __init__.py
│       ├── main.py               # FastAPI app factory & lifespan
│       ├── core/                 # Config, logging, DB, Redis, JWT auth, rate-limit, budget
│       ├── db/                   # SQLAlchemy 2.0 async models & repositories (M2+)
│       ├── schemas/              # Pydantic v2 schemas & Discriminated Unions (M1+)
│       ├── services/             # Parsing, chunking, embeddings, retrieval, reranking, LLM, evals
│       ├── agents/               # LangGraph Ingestion Profiler Agent & HITL graph (M4+)
│       ├── observability/        # Langfuse tracing helpers (M6)
│       └── api/
│           └── v1/               # FastAPI routers
├── tests/
│   ├── conftest.py
│   ├── unit/
│   ├── integration/
│   └── evals/                    # Milestone 6 DeepEval golden dataset suite
└── frontend/                     # Added in Milestone 4 (Vite + React 19 + TS + Tailwind v4)
```

> **Note:** Remove the unused PyCharm template file `src/main.py` during Milestone 1 so `src/chunk_me/main.py` is the single entrypoint.

### 0.2 Core PostgreSQL Schema Summary
Introduced cleanly via Alembic in Milestone 2 (and extended with `arena_runs` in Milestone 5 / trace columns as needed):

| Table | Purpose | Key Columns & Indexes |
| :--- | :--- | :--- |
| `documents` | Normalized extracted text & structural metadata for uploaded or seeded files | `id (UUID PK)`, `session_id (str nullable, indexed)`, `is_demo (bool)`, `filename`, `content_type`, `byte_size`, `sha256`, `raw_text (TEXT)`, `page_map (JSONB)`, `features (JSONB)`, `profiler_thread_id (str nullable)`, `expires_at (timestamptz nullable)`, `created_at` |
| `document_indexes` | One indexed strategy configuration per `(document_id, config_hash)` | `id (UUID PK)`, `document_id (FK -> documents CASCADE)`, `config_hash (str(64))`, `strategy (str)`, `config (JSONB)`, `status (pending\|running\|ready\|failed)`, `total_chunks`, `embedded_chunks`, `error_message`, `created_at`, **UNIQUE `(document_id, config_hash)`** |
| `chunks` | Text chunks, parent-child links, 768-dim embeddings, and full-text search vector | `id (UUID PK)`, `index_id (FK -> document_indexes CASCADE)`, `document_id (FK -> documents CASCADE)`, `parent_chunk_id (UUID self-FK nullable)`, `chunk_level (standard\|parent\|child)`, `chunk_index (int)`, `content (TEXT)`, `token_count (int)`, `page_number (int nullable)`, `section_path (str nullable)`, `metadata_json (JSONB)`, `embedding (vector(768) nullable)`, `tsv (TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED)` |
| `arena_runs` | Persisted single-turn Arena evaluations, retrieval telemetry, metrics, and judge verdicts | `id (UUID PK)`, `session_id (str nullable)`, `document_id (FK)`, `mode (model_comparison\|strategy_comparison)`, `query (TEXT)`, `index_a_id`, `index_b_id (nullable)`, `model_a`, `model_b`, `retrieval_a (JSONB)`, `retrieval_b (JSONB nullable)`, `response_a (TEXT)`, `response_b (TEXT)`, `metrics_a (JSONB)`, `metrics_b (JSONB)`, `eval_result (JSONB nullable)`, `langfuse_trace_id (str nullable)`, `created_at` |

- **Chunk Indexing Strategy:**
  - Partial HNSW index: `CREATE INDEX ix_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) WHERE embedding IS NOT NULL;` (keeps `parent` chunks with `embedding IS NULL` out of the vector index).
  - GIN index on `tsv`: `CREATE INDEX ix_chunks_tsv_gin ON chunks USING gin (tsv);`.
  - B-tree index on `(index_id, chunk_level)` for fast scoped filtering before/within RRF CTEs.

### 0.3 Critical Technical Decisions & Gotchas
1. **Two Postgres Drivers (`asyncpg` vs `psycopg`)**:
   - SQLAlchemy 2.0 async uses `asyncpg` (`postgresql+asyncpg://...`).
   - `langgraph-checkpoint-postgres` (`AsyncPostgresSaver`) uses `psycopg` (`postgresql://...`).
   - `Settings` will expose `database_url` (validated for `asyncpg`) plus a derived `checkpoint_database_url` property converting `postgresql+asyncpg://` -> `postgresql://` and preserving Neon `sslmode=require`.
2. **Neon Postgres & Upstash Redis ($0/mo Serverless Readiness)**:
   - Neon suspends idle compute: configure SQLAlchemy `pool_pre_ping=True`, `pool_recycle=300`, small pool sizes (`pool_size=5`, `max_overflow=5`), and explicit SSL handling when `sslmode=require` is present.
   - Upstash uses TLS (`rediss://`): `redis.asyncio.from_url()` handles `rediss://` natively when URL validation allows both `redis://` and `rediss://`.
3. **Hugging Face Spaces Iframe Auth & Streaming**:
   - HF Spaces embeds apps inside an iframe where third-party cookies are blocked -> use **`Authorization: Bearer <jwt>`** returned by `/api/v1/auth/login` and stored in browser `sessionStorage` / `localStorage`.
   - Native browser `EventSource` cannot send `Authorization` headers or `POST` JSON bodies -> the frontend uses native `fetch()` + `ReadableStream` SSE parsing (`@microsoft/fetch-event-source` or a small ~60-line zero-dependency typed parser; we use a clean native `fetch` `ReadableStream` parser per spec).
   - Avoid `X-Frame-Options: DENY` when `ALLOW_IFRAME_EMBEDDING=true`.
4. **FlashRank ONNX Without PyTorch Bloat**:
   - Run `Ranker` inference via `await asyncio.to_thread(...)` so the FastAPI event loop never blocks.
   - Store weights in configurable `FLASHRANK_CACHE_DIR` and pre-download `ms-marco-MiniLM-L-12-v2` at Docker build time (Milestone 7) so cold starts require zero runtime model downloads.
5. **Strict `mypy --strict` Compliance**:
   - Wrap untyped third-party libraries (`pymupdf`, `flashrank`, `deepeval`) inside thin, strictly typed service adapters. Add per-module `[[tool.mypy.overrides]]` in `pyproject.toml` **only** for external packages lacking `py.typed` stubs — never relax strictness on `src/chunk_me/`.

---

## Milestone 1: Project Skeleton, Tooling, Auth & Async FastAPI Foundation (Backend Only)

### Goal & Scope
Establish a rock-solid Python 3.12 async FastAPI foundation with strict static analysis (`ruff`, `mypy --strict`), local Docker Compose infrastructure (Postgres+pgvector, Redis, optional Langfuse), Neon/Upstash-compatible connection lifecycles, passcode-gated Bearer JWT auth, Redis sliding-window rate limiting, and a multiplexed `asyncio.TaskGroup` SSE proof-of-concept endpoint.

### Dependencies (`uv add`)
- **Runtime:**
  - `fastapi>=0.115`
  - `uvicorn[standard]>=0.32`
  - `pydantic>=2.10`
  - `pydantic-settings>=2.6`
  - `sqlalchemy[asyncio]>=2.0.36`
  - `asyncpg>=0.30`
  - `pgvector>=0.3.6`
  - `alembic>=1.14`
  - `redis>=5.2`
  - `structlog>=24.4`
  - `pyjwt>=2.10`
  - `httpx>=0.28`
- **Dev (`uv add --dev`):**
  - `ruff>=0.8`
  - `mypy>=1.13`
  - `pytest>=8.3`
  - `pytest-asyncio>=0.24`

### File Tree
```text
chunk_me/
├── .env.example
├── .gitignore                       # Exclude secrets, venvs, Python/tool caches, IDE files, Node/ONNX artifacts
├── docker-compose.yml
├── DEV_LOG.md
├── pyproject.toml                   # Update deps, scripts, ruff, mypy --strict, pytest config
├── src/
│   ├── main.py                      # DELETE unused PyCharm placeholder
│   └── chunk_me/
│       ├── __init__.py
│       ├── main.py                  # FastAPI app factory, lifespan, CORS, exception handlers
│       ├── core/
│       │   ├── __init__.py
│       │   ├── config.py            # pydantic-settings Settings (DB, Redis, Auth, Limits, Langfuse)
│       │   ├── logging.py           # structlog JSON/console setup + request_id contextvar
│       │   ├── database.py          # AsyncEngine (Neon SSL + pool_pre_ping), async_sessionmaker, get_db
│       │   ├── redis.py             # Async Redis client lifecycle + get_redis dependency
│       │   ├── security.py          # Passcode verification, HS256 Bearer JWT issue/verify, SessionUser
│       │   └── rate_limit.py        # Redis sliding-window ZSET rate limiter dependency
│       ├── schemas/
│       │   ├── __init__.py
│       │   ├── common.py            # HealthResponse, DependencyStatus, ErrorResponse
│       │   └── auth.py              # LoginRequest, TokenResponse, SessionClaims
│       └── api/
│           ├── __init__.py
│           └── v1/
│               ├── __init__.py
│               ├── router.py        # Mounts /health, /auth, /sse
│               ├── health.py        # GET /api/v1/health (checks Postgres SELECT 1 + Redis PING)
│               ├── auth.py          # POST /api/v1/auth/login, GET /api/v1/auth/me
│               └── sse_demo.py      # GET /api/v1/sse/demo (concurrent TaskGroup -> asyncio.Queue SSE)
└── tests/
    ├── __init__.py
    ├── conftest.py                  # AsyncClient ASGITransport fixture, test settings, fake/unit overrides
    └── unit/
        ├── test_config.py           # Settings validation, asyncpg->psycopg URL derivation
        ├── test_health.py           # Health endpoint ok + degraded 503 cases
        ├── test_auth.py             # Passcode check, JWT claims, expired/invalid token rejection
        ├── test_rate_limit.py       # Sliding window enforcement + 429 Retry-After
        └── test_sse_demo.py         # Multiplexed SSE emits interleaved stream_a/stream_b + done
```

### Core Modules & Contracts
1. **`core/config.py`**:
   - `Settings(BaseSettings)` with `model_config = SettingsConfigDict(env_file=".env", extra="ignore")`:
     - `app_env: Literal["development", "test", "production"] = "development"`
     - `port: int = 8000`
     - `database_url: str` (asyncpg URL; helper `sync_database_url` / `checkpoint_database_url` for psycopg & Neon SSL query params)
     - `redis_url: str` (supports `redis://` and `rediss://`)
     - `demo_passcode: str` (validated non-empty in prod)
     - `jwt_secret_key: SecretStr`, `jwt_ttl_hours: int = 24`
     - `rate_limit_requests_per_minute: int = 30`
     - `gemini_api_key: SecretStr | None = None`, `openrouter_api_key: SecretStr | None = None` (optional in M1 so tests & healthcheck run without live keys)
     - `langfuse_public_key`, `langfuse_secret_key`, `langfuse_host` (optional)
     - `cors_origins: list[str]`, `allow_iframe_embedding: bool = True`
2. **`core/database.py`**:
   - `create_async_engine_from_settings(settings)` normalizing `sslmode=require` into `asyncpg` `connect_args={"ssl": "require"}` (since `asyncpg` does not accept `sslmode` in DSN the way `psycopg` does!), with `pool_pre_ping=True`, `pool_recycle=300`.
3. **`core/security.py`**:
   - Constant-time passcode check (`hmac.compare_digest`).
   - Issues HS256 JWT containing `sub` (`session:<uuid>`), `session_id` (`uuid4`), `role` (`"demo"`), `iat`, `exp`.
   - `get_current_session` FastAPI dependency extracting `HTTPBearer` token and returning typed `SessionClaims`.
4. **`core/rate_limit.py`**:
   - Atomic Redis Lua or pipeline sliding-window counter (`ZREMRANGEBYSCORE` + `ZCARD` + `ZADD` + `EXPIRE`) keyed by `rl:{session_id}:{bucket}` returning `429 Too Many Requests` with `Retry-After` header.
5. **`api/v1/sse_demo.py`**:
   - Demonstrates the exact concurrency primitive used later in Milestone 5: `asyncio.TaskGroup` spawning two producers (`producer_a`, `producer_b`) pushing typed SSE frames onto a shared bounded `asyncio.Queue[str | None]`, drained by an `async def event_generator()` inside `StreamingResponse(..., media_type="text/event-stream")` with `Cache-Control: no-cache` and `X-Accel-Buffering: no`.
6. **`docker-compose.yml`**:
   - `postgres`: `pgvector/pgvector:pg16` on `5432` with healthcheck (`pg_isready`) and persistent volume.
   - `redis`: `redis:7-alpine` on `6379` with healthcheck (`redis-cli ping`).
   - `langfuse-*`: gated under `profiles: ["observability"]` so default `docker compose up -d` starts fast & lightweight (~250MB RAM).
7. **`.gitignore` (GitHub Push Safety)**:
   - Exclude environment & secret files (`.env`, `.env.*` while explicitly keeping `!.env.example`), virtual environments (`.venv/`), Python bytecode & tool caches (`__pycache__/`, `*.py[cod]`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/`, `.coverage`, `htmlcov/`), IDE & OS files (`.idea/`, `.vscode/`, `.DS_Store`), frontend build/deps (`frontend/node_modules/`, `frontend/dist/`), local model caches (`.cache/` / FlashRank ONNX weights), and log files (`*.log`).

### Verification Steps & Definition of Done
1. `docker compose up -d` -> Postgres & Redis healthy.
2. `uv run ruff check .` and `uv run ruff format --check .` -> 0 errors.
3. `uv run mypy .` -> 0 errors under strict mode.
4. `uv run pytest` -> all Milestone 1 unit tests pass.
5. Manual smoke test: start `uv run uvicorn chunk_me.main:app --reload`, verify `GET /api/v1/health` returns `200`, `POST /api/v1/auth/login` issues a JWT, and `curl -N -H "Authorization: Bearer ..." http://localhost:8000/api/v1/sse/demo` streams interleaved SSE events.
6. Append Milestone 1 entry to `DEV_LOG.md`.

---

## Milestone 2: Polymorphic Chunking Engine, DB Schema & Async Ingestion Pipeline (Backend Only)

### Goal & Scope
Build the core data model, Alembic migrations, Pydantic v2 polymorphic chunking configurations, all 4 chunking splitters, document parser (PDF/MD/TXT), batched Gemini embedding service with Redis caching, and asynchronous background indexing pipeline.

### Dependencies (`uv add`)
- `pymupdf>=1.25` & `pymupdf4llm>=0.0.17` (digital PDF extraction & markdown structure preservation)
- `tiktoken>=0.8` (deterministic token counting across chunkers)
- `google-genai>=1.0` (Gemini `gemini-embedding-001` at 768 dims via `output_dimensionality=768`)
- `tenacity>=9.0` (exponential backoff retries for embedding API transient errors)
- `numpy>=2.1` (cosine distance breakpoint computation in `semantic` chunker)

### File Tree
```text
chunk_me/
├── alembic.ini
├── alembic/
│   ├── env.py                       # Async Alembic runner using Settings.database_url
│   └── versions/
│       └── 0001_initial_schema.py   # pgvector extension, documents, document_indexes, chunks, indexes
├── src/chunk_me/
│   ├── db/
│   │   ├── __init__.py
│   │   ├── base.py                  # DeclarativeBase + TimestampMixin
│   │   └── models.py                # Document, DocumentIndex, Chunk, ArenaRun (or ArenaRun in M5)
│   ├── schemas/
│   │   ├── chunking.py              # Discriminated Union ChunkingConfig + canonical_hash()
│   │   └── documents.py             # DocumentSummary, IndexJobStatus, ParseResult
│   └── services/
│       ├── parser.py                # DocumentParser (PDF via pymupdf4llm, MD, TXT; <=10MB)
│       ├── embeddings.py            # GeminiEmbeddingService (Semaphore, batching, Redis cache)
│       ├── chunkers/
│       │   ├── __init__.py
│       │   ├── base.py              # Chunker Protocol + ChunkDraft dataclass
│       │   ├── factory.py           # Strategy registry dispatching ChunkingConfig -> Chunker
│       │   ├── recursive.py         # RecursiveCharacterChunker
│       │   ├── parent_child.py      # ParentChildChunker (produces parent + linked child drafts)
│       │   ├── semantic.py          # SemanticChunker (sentence split + embedding breakpoint percentile)
│       │   └── markdown.py          # MarkdownHeaderChunker (header hierarchy + max_chunk_size cap)
│       └── indexing.py              # Async background indexer + idempotent (document_id, config_hash)
└── tests/
    ├── unit/
    │   ├── test_chunking_schemas.py # Discriminated Union validation, overlap < size, deterministic hash
    │   ├── test_chunkers.py         # All 4 splitters including parent_child links & semantic breakpoints
    │   ├── test_parser.py           # PDF/MD/TXT parsing, size limit, empty/corrupt file errors
    │   └── test_embeddings.py       # Batching, Redis cache hit/miss, Semaphore concurrency bound
    └── integration/
        └── test_indexing_db.py      # Real Postgres + pgvector persistence & partial HNSW verification
```

### Core Components & Contracts
1. **`ChunkingConfig` Discriminated Union (`schemas/chunking.py`)**:
   - `RecursiveConfig(strategy="recursive", chunk_size=512, chunk_overlap=64, separators=["\n\n", "\n", ". ", " ", ""])` (model validator: `0 <= chunk_overlap < chunk_size`).
   - `ParentChildConfig(strategy="parent_child", parent_chunk_size=1200, child_chunk_size=256, child_overlap=32)` (`child_overlap < child_chunk_size < parent_chunk_size`).
   - `SemanticConfig(strategy="semantic", breakpoint_threshold=0.75, min_chunk_size=128)` (`0.1 <= breakpoint_threshold <= 0.99`).
   - `MarkdownConfig(strategy="markdown", headers_to_split_on=["#", "##", "###"], max_chunk_size=800, strip_headers=False)`.
   - `ChunkingConfig = Annotated[RecursiveConfig | ParentChildConfig | SemanticConfig | MarkdownConfig, Field(discriminator="strategy")]`.
   - `compute_config_hash(config: ChunkingConfig) -> str`: `sha256` over canonical sorted JSON (`model_dump_json` / `json.dumps(sort_keys=True)`).
2. **`DocumentParser` (`services/parser.py`)**:
   - Validates extension (`.pdf`, `.md`, `.txt`) and size (`<= 10 MB`).
   - Offloads `pymupdf` / `pymupdf4llm` extraction to `asyncio.to_thread`; produces normalized text, `page_map` (start/end char offsets per page for PDFs so chunks retain `page_number`), and file `sha256`. Rejects scanned/image-only PDFs with a clear `422` message explaining OCR is out of scope.
3. **`GeminiEmbeddingService` (`services/embeddings.py`)**:
   - Calls `google-genai` `models.embed_content` with `model="gemini-embedding-001"`, `output_dimensionality=768`, and `task_type="RETRIEVAL_DOCUMENT"` (indexing) or `"RETRIEVAL_QUERY"` (search).
   - Computes cache key `emb:v1:gemini-embedding-001:768:{task_type}:{sha256(text)}`; fetches hits in one `MGET`, embeds only cache misses in batches (e.g. 64 texts/batch) bounded by `asyncio.Semaphore(settings.embedding_concurrency)` with `tenacity` backoff, and writes back with `MSET` + TTL.
4. **Indexing Pipeline (`services/indexing.py`)**:
   - Idempotent on `(document_id, config_hash)`: if an index is already `ready`, returns it immediately without re-embedding.
   - For `parent_child`, inserts parent chunks (`chunk_level="parent"`, `embedding=None`) first, flushes to get UUIDs, then embeds only child chunks (`chunk_level="child"`, `parent_chunk_id=...`).
   - Updates `DocumentIndex.embedded_chunks` incrementally so UI progress polling works smoothly in Milestone 4.

### Verification Steps & Definition of Done
1. `uv run alembic upgrade head` succeeds cleanly against local Docker Postgres+pgvector.
2. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
3. `uv run pytest` -> unit tests for all 4 chunkers, parser, embedding cache/semaphore, and DB integration test pass.
4. Append Milestone 2 entry to `DEV_LOG.md`.

---

## Milestone 3: Hybrid Search (RRF), Parent-Child Hydration & FlashRank Reranking (Backend Only)

### Goal & Scope
Implement the two-stage retrieval engine combining dense `pgvector` similarity and sparse PostgreSQL Full-Text Search via Reciprocal Rank Fusion (RRF), parent-child context hydration, local ONNX Cross-Encoder reranking via `FlashRank`, and structured Retrieval Telemetry.

### Dependencies (`uv add`)
- `flashrank>=0.2.10` (ONNX Runtime CPU Cross-Encoder using `ms-marco-MiniLM-L-12-v2`, ~100MB, zero PyTorch)

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── schemas/
│   │   └── retrieval.py             # RetrieveRequest, RetrievedChunk, RetrievalTelemetry, RetrieveResponse
│   ├── services/
│   │   ├── reranker.py              # Reranker Protocol + FlashRankReranker (asyncio.to_thread)
│   │   └── retrieval.py             # HybridRetrievalService (embed -> RRF SQL -> hydrate -> rerank)
│   └── api/v1/
│       └── retrieval.py             # POST /api/v1/documents/{document_id}/retrieve (debug/test endpoint)
└── tests/
    ├── unit/
    │   ├── test_reranker.py         # FlashRank wrapper, score mapping, empty input, thread offload
    │   └── test_hydration.py        # Parent deduplication & best-child score retention
    └── integration/
        └── test_hybrid_retrieval.py # End-to-end RRF SQL + parent-child hydration + rerank on Postgres
```

### Core Components & Contracts
1. **RRF Hybrid SQL Query (`services/retrieval.py`)**:
   - Scoped strictly to `index_id` (single document + single strategy) and `embedding IS NOT NULL` (automatically targeting standard chunks or child chunks).
   - **Vector CTE**: top `candidate_k` (e.g., `max(top_k * 4, 30)`) ordered by `embedding <=> :query_vec` (`dense_rank`, `dense_score = 1 - distance`).
   - **Lexical CTE**: top `candidate_k` matching `tsv @@ websearch_to_tsquery('english', :query)` ordered by `ts_rank_cd(tsv, ...)` (`sparse_rank`, `sparse_score`).
   - **RRF Fusion CTE**: `FULL OUTER JOIN` on `chunk_id`, computing `rrf_score = COALESCE(1.0 / (:rrf_k + dense_rank), 0) + COALESCE(1.0 / (:rrf_k + sparse_rank), 0)` (default `rrf_k = 60`).
2. **Parent-Child Hydration**:
   - If matched chunks have `parent_chunk_id IS NOT NULL`, bulk-fetch parent chunks in one `SELECT ... WHERE id IN (...)` query.
   - Deduplicate by `parent_chunk_id` (keeping the highest-scoring matched child snippet as `matched_excerpt`, while substituting `content = parent.content` so both FlashRank and the LLM evaluate the full parent context).
3. **`FlashRankReranker` (`services/reranker.py`)**:
   - Lazily initialized singleton stored on `app.state` (using `settings.flashrank_cache_dir`, model `ms-marco-MiniLM-L-12-v2`), wrapped in `await asyncio.to_thread(self._rerank_sync, query, passages)`.
   - Preserves `dense_score`, `sparse_score`, `rrf_score`, and attaches `rerank_score` so the Telemetry UI (Milestone 6) can visualize rank shifts (`raw_rank` vs `final_rank`).
4. **`RetrievalTelemetry`**:
   - Captures `embed_ms`, `db_search_ms`, `rerank_ms`, `total_ms`, `dense_candidates`, `sparse_candidates`, `fused_candidates`, `reranker_enabled`, and `strategy`.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
2. `uv run pytest` -> unit & Postgres integration tests verify dense-only match, exact-keyword FTS match, RRF boost when both match, parent-child deduplicated hydration, and rerank score ordering.
3. Append Milestone 3 entry to `DEV_LOG.md`.

---

## Milestone 4: LangGraph Ingestion Profiler Agent (HITL), Demo Seed & Frontend Shell (Part 1)

### Goal & Scope
Deliver the end-to-end Ingestion & Strategy Selection experience:
- **Backend:** Structural document analyzer, initial `GeminiProvider` structured-output client, LangGraph `StateGraph` with `AsyncPostgresSaver` and `interrupt()` HITL approval, document/index REST endpoints, and an idempotent demo seeder for 2–3 pre-indexed read-only demo documents.
- **Frontend (Part 1):** Scaffold `frontend/` (Vite + React 19 + TypeScript strict + Tailwind v4), Passcode Login Gate (Bearer JWT), interactive fracturing `ChunkMe` logo, and the complete Left Pane (demo/uploaded doc switcher, Profiler recommendation card, dynamic polymorphic strategy form, HITL Approve & Index trigger, indexing progress, and "+ Add Strategy").

### Dependencies
- **Backend (`uv add`):**
  - `langgraph>=0.2.60`
  - `langgraph-checkpoint-postgres>=2.0`
  - `psycopg[binary,pool]>=3.2`
- **Frontend (`frontend/package.json`):**
  - `react@^19`, `react-dom@^19`, `lucide-react`, `tailwindcss@^4`, `@tailwindcss/vite`
  - Dev: `typescript`, `vite`, `@vitejs/plugin-react`, `@types/react`, `@types/react-dom`

### File Tree
```text
chunk_me/
├── scripts/
│   └── seed_demo.py                 # Seeds 3 curated demo docs (e.g. Technical RFC, API Docs, Dense Paper) across 2 strategies each
├── src/chunk_me/
│   ├── services/
│   │   ├── analyzer.py              # DocumentStructureAnalyzer -> DocumentFeatures (zero full-doc LLM cost)
│   │   └── llm/
│   │       ├── __init__.py
│   │       ├── base.py              # LLMProvider Protocol + ModelSpec + LLMChunk + LLMResult
│   │       └── gemini.py            # GeminiProvider (structured output needed in M4; streaming completed in M5)
│   ├── agents/
│   │   ├── __init__.py
│   │   └── profiler.py              # LangGraph StateGraph + AsyncPostgresSaver + interrupt() HITL
│   ├── schemas/
│   │   └── profiler.py              # DocumentFeatures, ProfilerRecommendation, ApproveIndexRequest
│   └── api/v1/
│       ├── documents.py             # Upload, list, get, delete (session-owned), approve HITL, manual add-index
│       └── indexes.py               # GET /api/v1/indexes/{index_id} status/progress
└── frontend/
    ├── index.html
    ├── package.json
    ├── tsconfig.json                # strict: true
    ├── vite.config.ts               # Proxy /api -> localhost:8000 in dev
    └── src/
        ├── App.tsx                  # Auth gate + 3-pane workbench shell
        ├── api/
        │   ├── client.ts            # Typed fetch wrapper attaching Authorization: Bearer <jwt>
        │   └── types.ts             # Mirrors Pydantic schemas & Discriminated Union ChunkingConfig
        └── components/
            ├── Header.tsx           # Interactive fracturing ChunkMe SVG/CSS logo + mode badge + logout
            ├── LoginGate.tsx        # Passcode / demo-invite gate
            └── left-pane/
                ├── LeftPane.tsx
                ├── DocumentSelector.tsx  # Pre-seeded Demo Docs (read-only badge) + Session Uploads
                ├── UploadDropzone.tsx    # PDF/MD/TXT upload (<=10MB)
                ├── ProfilerCard.tsx      # Extracted structural features + AI recommendation reasoning
                ├── StrategyForm.tsx      # Dynamic polymorphic form switching on ChunkingConfig.strategy
                └── IndexList.tsx         # Ready/Running index badges + "+ Add Strategy" modal/drawer
```

### Core Flows & API Contracts
1. **LangGraph Profiler (`agents/profiler.py`)**:
   - Nodes: `extract_features` -> `recommend_config` (calls `GeminiProvider.generate_structured(..., ProfilerRecommendation)`) -> `human_approval` (calls `langgraph.types.interrupt({"features": ..., "recommended_config": ..., "reasoning": ...})`) -> `enqueue_indexing_job` (creates `DocumentIndex(status="pending")` and schedules background `asyncio.create_task` indexing).
   - Uses `AsyncPostgresSaver` initialized in FastAPI `lifespan` via `AsyncConnectionPool(settings.checkpoint_database_url, kwargs={"autocommit": True, "prepare_threshold": 0})` + `await checkpointer.setup()`.
2. **Endpoints**:
   - `POST /api/v1/documents/upload`: Multipart upload -> `DocumentParser` -> saves `Document(session_id=user.session_id)` -> invokes Profiler graph until `interrupt()` -> returns `document`, `features`, `recommendation`, `thread_id`.
   - `POST /api/v1/documents/{document_id}/approve`: Accepts `ChunkingConfig` (approved or user-edited) -> resumes LangGraph with `Command(resume=approved_config)` -> returns `DocumentIndex` (`pending`/`running`).
   - `POST /api/v1/documents/{document_id}/indexes`: Directly creates/triggers indexing for a 2nd/3rd `ChunkingConfig` on an existing document (blocked for `is_demo` docs unless pre-seeded, or allowed only for user's own session docs).
   - `GET /api/v1/documents`: Lists `is_demo=True` documents + current `session_id` documents with their `DocumentIndex` statuses.
   - `GET /api/v1/indexes/{index_id}`: Polled by UI every ~1s while `status in ("pending", "running")` to show `embedded_chunks / total_chunks`.
3. **Interactive `ChunkMe` Logo**:
   - Custom multi-polygon SVG / CSS grid wordmark that splits into slightly displaced, color-accented "chunks" with subtle vector-coordinate / token micro-badges on hover (`prefers-reduced-motion` respected).

### Verification Steps & Definition of Done
1. Backend: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest` (including mocked-LLM LangGraph `interrupt()` + `Command(resume=...)` test).
2. Demo seed: `uv run python scripts/seed_demo.py` populates 3 demo docs across 2 strategies idempotently.
3. Frontend: `cd frontend && npm run build` (`tsc -b && vite build`) succeeds with 0 TypeScript errors.
4. Manual verification: log in with passcode, inspect pre-seeded demo docs, upload a sample `.md`/`.pdf`, inspect Profiler recommendation, edit a chunk parameter, click Approve & Index, and watch progress transition to `ready`.
5. Append Milestone 4 entry to `DEV_LOG.md`.

---

## Milestone 5: Dual-Mode Parallel Arena, Multiplexed SSE & Chat UI (Part 2)

### Goal & Scope
Build the core side-by-side **Dual-Mode Arena** (comparing either **Model A vs Model B** or **Strategy A vs Strategy B**) with concurrent `asyncio.TaskGroup` streaming over a single multiplexed `POST` SSE endpoint, exact TTFT/token/USD cost accounting, inline clickable citations, and scrollable single-turn evaluation history.

### Dependencies
- **Backend (`uv add`):**
  - `openai>=1.58` (typed `AsyncOpenAI` client configured for OpenRouter `https://openrouter.ai/api/v1`, requesting `stream_options={"include_usage": True}`)
- **Frontend (`frontend/package.json`):**
  - `react-markdown`, `remark-gfm` (clean markdown rendering for Arena answers; custom citation badge `[1]` component)

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── services/
│   │   ├── llm/
│   │   │   ├── base.py              # Expand with stream() AsyncIterator[LLMStreamEvent] & ModelCatalog
│   │   │   ├── catalog.py           # Curated allowlist of Gemini + OpenRouter models & pricing/1M tokens
│   │   │   ├── gemini.py            # Async streaming + usage + TTFT + retries/timeouts
│   │   │   └── openrouter.py        # OpenRouterProvider (AsyncOpenAI + usage/cost extraction)
│   │   └── arena.py                 # ArenaService (model_comparison & strategy_comparison + TaskGroup SSE)
│   ├── schemas/
│   │   └── arena.py                 # ArenaStreamRequest, SSEEvent payloads, SideMetrics, ArenaRunRead
│   └── api/v1/
│       └── arena.py                 # POST /api/v1/arena/stream, GET /api/v1/arena/runs, GET /api/v1/models
└── frontend/src/components/center-pane/
    ├── CenterArenaPane.tsx          # Mode toggle, run history feed, prompt composer
    ├── ArenaControls.tsx            # Model A vs B / Strategy A vs B selectors + Rerank toggle + Top-K
    ├── ArenaRunCard.tsx             # Single-turn trial card (Query + Side A & Side B columns)
    ├── StreamColumn.tsx             # Live markdown stream, clickable [n] citations, TTFT/Tokens/Cost pills
    └── useArenaStream.ts            # Native fetch() ReadableStream SSE parser + AbortController
```

### Core Components & SSE Multiplexing Contract
1. **Two Arena Modes (`ArenaStreamRequest`)**:
   - `mode: "model_comparison"`: requires `document_id`, `index_a_id`, `model_a`, `model_b`. Executes **1 shared retrieval** via `HybridRetrievalService`.
   - `mode: "strategy_comparison"`: requires `document_id`, `index_a_id`, `index_b_id`, `model_a` (shared model used on both sides). Executes **2 parallel retrievals** via `asyncio.TaskGroup`.
2. **Grounded RAG Prompt & Citation Format**:
   - Context chunks injected as `[1] (Page X | Section Y)\n<content>`, `[2] ...`.
   - System prompt instructs the LLM to answer strictly from provided context and cite claims inline with `[1]`, `[2]` (never inventing indices).
3. **Multiplexed SSE Event Protocol (`POST /api/v1/arena/stream`)**:
   - `event: run_started` -> `{"run_id": "...", "mode": "...", "created_at": "..."}`
   - `event: retrieval` -> `{"side": "shared" | "a" | "b", "chunks": [...], "telemetry": {...}}`
   - `event: delta` -> `{"side": "a" | "b", "text": "..."}`
   - `event: metrics` -> `{"side": "a" | "b", "ttft_ms": 312.4, "total_ms": 1840.2, "input_tokens": 1420, "output_tokens": 385, "cost_usd": 0.00042}`
   - `event: error` -> `{"side": "a" | "b" | "global", "message": "..."}` (if Side A fails/times out, Side B finishes cleanly without crashing the `TaskGroup`)
   - `event: streams_done` -> `{"run_id": "..."}`
   - `event: eval_result` -> (stubbed/omitted in M5, populated live in Milestone 6)
   - `event: done` -> `{"run_id": "..."}`
4. **Persistence**:
   - Once both streams settle, persist the `ArenaRun` row in Postgres so `GET /api/v1/arena/runs?document_id=...` restores past trials on reload.

### Verification Steps & Definition of Done
1. Backend: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest` (unit tests with fake async-generator providers verifying concurrent `delta` interleaving, TTFT calculation, per-side error isolation, and both Arena modes).
2. Frontend: `cd frontend && npm run build` passes with 0 errors.
3. Manual verification: run both a `Model A vs B` query (e.g., Gemini Flash vs Claude/Llama via OpenRouter) and a `Strategy A vs B` query on a demo document; confirm concurrent token streaming, metrics badges, and clickable `[n]` citations.
4. Append Milestone 5 entry to `DEV_LOG.md`.

---

## Milestone 6: Observability (Langfuse), Live & Offline Evals & Telemetry UI (Part 3)

### Goal & Scope
Instrument the entire AI lifecycle with **Langfuse** tracing, add fast (<2–3s) live **LLM-as-a-Judge** + programmatic citation evaluation streamed over SSE, build an offline **DeepEval** golden-dataset `pytest` suite, and implement the Right Telemetry Pane in the React UI.

### Dependencies
- **Backend (`uv add`):**
  - `langfuse>=2.57` (or latest v3 SDK checked against installed package before coding)
  - `uv add --dev deepeval>=2.0` (kept in dev dependencies so production Docker image stays lean!)

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── observability/
│   │   ├── __init__.py
│   │   └── langfuse_client.py       # Safe no-op fallback when keys unset; trace/span/generation/score helpers
│   ├── services/
│   │   └── evaluator.py             # Programmatic [n] citation check + Gemini Flash structured LLM-as-a-Judge
│   └── schemas/
│       └── evals.py                 # SideEvalScore, ArenaEvalResult, CitationCheckResult
├── tests/
│   ├── unit/
│   │   └── test_evaluator.py        # Citation regex checks (valid, out-of-range, uncited) + judge schema
│   └── evals/
│       ├── golden_dataset.json      # 8–10 Q&A pairs + expected facts across the pre-seeded demo docs
│       └── test_rag_golden.py       # @pytest.mark.eval DeepEval Faithfulness & AnswerRelevancy suite
└── frontend/src/components/right-pane/
    ├── RightTelemetryPane.tsx       # Tabs/sections for Selected Run Telemetry & Session Benchmarks
    ├── LatencyBreakdown.tsx         # Embed / DB RRF / FlashRank waterfall bars
    ├── ChunksInspector.tsx          # Unified (Model mode) or Tabbed A/B (Strategy mode) chunks, raw vs reranked scores, citation highlight sync
    ├── EvalVerdictCard.tsx          # Winner badge, Faithfulness / Relevancy / Citation Accuracy bars, Judge reasoning
    └── SessionBenchmarks.tsx        # Aggregate wins, avg TTFT, avg cost, avg eval scores across session runs
```

### Core Components & Contracts
1. **Langfuse Tracing (`observability/langfuse_client.py`)**:
   - Root trace per `ArenaRun` (tagged with `mode`, `document_id`, `strategy`, `session_id`) containing child spans for `retrieval` (and `rerank`) plus generations for `model_a` and `model_b` (with token usage & cost), and the `llm_judge` span.
   - Profiler LangGraph runs traced via Langfuse callback/handler or explicit node spans.
   - Gracefully degrades to a typed no-op when `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` are unset (local tests & offline dev).
2. **Live Arena Evaluator (`services/evaluator.py`)**:
   - **Programmatic Citation Check**: parses all `[n]` references in Side A & Side B answers, verifies `1 <= n <= len(retrieved_chunks)`, detects hallucinated indices (`[99]`) and uncited factual answers.
   - **Structured `LLM-as-a-Judge`**: single fast call (or two parallel calls via `TaskGroup` with a strict 6s timeout) to `gemini-2.5-flash` returning `ArenaEvalResult`:
     - Per side: `faithfulness (0.0–1.0)`, `answer_relevancy (0.0–1.0)`, `citation_accuracy (0.0–1.0)`, `notes`.
     - Overall: `winner: Literal["a", "b", "tie"]`, `reasoning: str`.
   - Emitted on the still-open Arena SSE stream as `event: eval_result` right after `streams_done`, persisted on `ArenaRun.eval_result`, and logged as numeric Langfuse scores.
3. **Offline Golden Dataset Suite (`tests/evals/test_rag_golden.py`)**:
   - Marked `@pytest.mark.eval` and skipped by default unless `--run-evals` is passed (so `uv run pytest` remains fast and free of external LLM calls).
   - Evaluates the real `HybridRetrievalService` + `ArenaService` answer pipeline against `golden_dataset.json` using `DeepEval` (`FaithfulnessMetric`, `AnswerRelevancyMetric`, `ContextualPrecisionMetric`) with configurable pass thresholds.
4. **Citation Click-to-Highlight Sync**:
   - Clicking `[2]` in Side A or Side B (Center Pane) selects that run in the Right Telemetry Pane, switches to the corresponding chunk tab (in `strategy_comparison` mode), scrolls to Chunk `[2]`, and pulses a highlight ring.

### Verification Steps & Definition of Done
1. Backend: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest` -> all pass.
2. Eval suite smoke run: `uv run pytest --run-evals -m eval` passes against golden dataset (when Gemini key is present).
3. Frontend: `cd frontend && npm run build` passes cleanly.
4. Manual verification: submit an Arena query, verify live `eval_result` winner badge appears within ~2–3s of stream completion, click `[1]` citation to verify Right Pane chunk inspection & highlight sync, and inspect the trace in Langfuse Cloud (or local `--profile observability` Langfuse).
5. Append Milestone 6 entry to `DEV_LOG.md`.

---

## Milestone 7: Production Hardening & $0/mo Single-Container Deployment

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

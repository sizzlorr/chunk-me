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
- **[Resolved — M2–M3 / CI] In-Memory Fakes in Milestone 1 Tests:** `../tests/conftest.py` uses `FakeRedis` (implementing the sliding-window ZSET semantics in Python) and `FakeAsyncEngine` so `uv run pytest` runs in ~70ms without Docker. The trade-off is that real Redis Lua execution and `asyncpg` SSL handshakes are only verified against live Postgres/Redis containers (planned for integration tests in Milestones 2–3).
- **Stateless JWT Revocation Trade-off:** Because Bearer JWTs are stateless (`exp = 24h`) and there is no `users` or `revoked_tokens` table, leaking a session token cannot be individually revoked before expiry; rotating `JWT_SECRET_KEY` or `DEMO_PASSCODE` invalidates active/new sessions instead.
- **[Resolved — Hardening Batch 1 / IMP-06] Rate-Limit Bypass on Fake Headers:** `_client_ip_from_request` trusts the first hop of `X-Forwarded-For` so rate limiting distinguishes visitors behind HF Spaces / Render proxies, which assumes a trusted reverse proxy in production rather than direct unproxied internet exposure.
- **[Resolved — Hardening Batch 1 / IMP-07] Rate Limiter Failure Mode:** If Redis goes down, `SlidingWindowRateLimiter.check()` raises and fails closed (`500`) on rate-limited endpoints rather than silently allowing unbounded LLM traffic — intentional for protecting API credits on a `$0/mo` deployment, though less resilient for non-LLM routes if Redis blips.

### 6. Future Improvements
- **[Done — M2–M3 / CI] Real Redis / Postgres Integration Fixture:** Add an opt-in or Testcontainers/Docker-backed integration test verifying the exact Lua script against real Redis and `SELECT 1` against `pgvector/pgvector:pg16`.
- **[Done — Hardening Batch 1 / IMP-06; Cloud Run IP observability in M21] Trusted Proxy Middleware:** Restrict `X-Forwarded-For` parsing via configured trusted proxy CIDRs (e.g., Uvicorn `--proxy-headers` / Starlette middleware) instead of trusting raw client headers unconditionally.
- **[Done — Hardening Batch 1 / IMP-07] Degraded-Mode Rate Limiter Circuit Breaker:** Add a bounded in-memory fallback token bucket for non-expensive endpoints if Redis experiences transient Upstash network blips, while keeping strict Redis enforcement on Arena/Indexing endpoints.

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
- **[Resolved — Ops Polish Batch 3 / IMP-12] Module-Level `app = create_app()` in `src/chunk_me/main.py`:** Importing `chunk_me.main` eagerly initializes `Settings()`, which meant unit test modules importing `create_app` at collection time read `.env` on disk before fixtures ran. Decoupling `src/chunk_me/__init__.py` prevented `alembic` from triggering eager app creation, while moving `create_app()` behind a Uvicorn factory or lazy ASGI entrypoint remains a clean follow-up.
- **Batch-Level Commits in `IndexingService`:** Committing `DocumentIndex.embedded_chunks` after each embedding batch enables live UI progress polling in Milestone 4, at the cost of extra DB round-trips per batch; if an error occurs mid-way, partially inserted chunks are cleaned up on the next retry via `get_or_create_index()`.
- **Offline Fakes vs. Live Gemini API:** Unit and DB integration tests inject deterministic/fake embedding functions so `uv run pytest` stays offline, fast, and free of API spend; live Gemini embedding calls will be exercised end-to-end when demo seeding and live evals run in Milestones 4 and 6.

### 6. Future Improvements
- **[Done — Ops Polish Batch 3 / IMP-12] Lazy FastAPI App Factory (`--factory`):** Serve `chunk_me.main:create_app` with Uvicorn's `--factory` flag so module imports never read `.env` or instantiate settings prematurely.
- **Chunk Batch Copy / `pgvector` Bulk Tuning:** Switch high-volume chunk inserts to async `COPY` or larger tuned batches if multi-hundred-page PDFs are supported beyond the current ~10 MB limit.
- **Distributed Worker Queue:** Move `start_background_indexing` from in-process `asyncio.create_task` to an external worker (e.g., ARQ / Redis Streams) if ChunkMe scales beyond a single container instance.

---

## Milestone 3: Hybrid Search (RRF), Parent-Child Hydration & FlashRank Reranking

### 1. Milestone Goal & Architecture Decisions
- **Goal:** Build the two-stage retrieval pipeline combining dense `pgvector` cosine similarity and sparse PostgreSQL Full-Text Search via Reciprocal Rank Fusion (RRF), parent-child context hydration, local ONNX Cross-Encoder reranking via `FlashRank`, structured `RetrievalTelemetry`, and the debug/inspection retrieval endpoint (`POST /api/v1/documents/{document_id}/retrieve`).
- **Single-Query PostgreSQL CTE RRF Fusion:** Executing the dense vector CTE (`embedding <=> CAST(:query_vec AS vector)`), lexical FTS CTE (`tsv @@ websearch_to_tsquery('english', :query_text)`), and `FULL OUTER JOIN` RRF scoring in one database round-trip minimizes latency against remote serverless Postgres (Neon) while keeping queries strictly scoped to `index_id = :index_id AND embedding IS NOT NULL`.
- **Parent-Child Hydration Before Reranking:** Matched child chunks are bulk-hydrated with their parent rows (`SELECT ... FROM chunks WHERE id IN (...)`) and deduplicated by `parent_chunk_id` **before** FlashRank runs. Keeping the highest-scoring matched child's scores (`dense_score`, `sparse_score`, `rrf_score`) and `matched_excerpt` while passing full parent `content` to FlashRank gives the cross-encoder complete context without redundant parent scoring.
- **Lazy, Thread-Safe ONNX Reranker (`FlashRankReranker`):** Initializing `flashrank.Ranker` lazily behind a `threading.Lock` avoids slowing FastAPI startup or requiring model weights in offline unit tests, while `asyncio.to_thread(...)` ensures ONNX Runtime CPU inference never blocks the event loop. Using fresh passage dicts isolates callers from FlashRank's in-place dict mutation, and casting `numpy.float32` scores to Python `float` guarantees clean JSON/Pydantic serialization.

### 2. Key Files & Code Walkthrough
- `pyproject.toml`, `src/chunk_me/core/config.py`, `.env.example`: Added `flashrank>=0.2.10`, targeted `[[tool.mypy.overrides]]` for untyped `flashrank`, and retrieval/reranker settings (`flashrank_model_name`, `flashrank_cache_dir`, `flashrank_max_length`, `retrieval_default_top_k`, `retrieval_rrf_k`, `retrieval_candidate_multiplier`, `retrieval_min_candidates`).
- `src/chunk_me/main.py`: Wired `app.state.embedding_provider` (`GeminiEmbeddingService`) and lazy `app.state.reranker` (`FlashRankReranker`) in `_lifespan`.
- `src/chunk_me/schemas/{retrieval.py,__init__.py}`: Added `RetrieveRequest`, `RetrievedChunk` (preserving `raw_rank` vs `final_rank`, `dense_score`, `sparse_score`, `rrf_score`, `rerank_score`, `matched_excerpt`), `RetrievalTelemetry`, and `RetrieveResponse`.
- `src/chunk_me/services/reranker.py`: Defined `Reranker` Protocol, `RerankCandidate`/`RerankScore` dataclasses, and `FlashRankReranker` with fast-paths for empty/blank/non-positive `top_k` inputs and `asyncio.to_thread` offloading.
- `src/chunk_me/services/retrieval.py`: Implemented `HybridRetrievalService` (session-scoped authorization, `IndexNotFoundError`/`IndexNotReadyError`, RRF CTE query, bulk parent hydration via `hydrate_parent_child_candidates()`, optional FlashRank reranking, and timing/funnel telemetry).
- `src/chunk_me/api/v1/{retrieval.py,router.py}`: Added `POST /api/v1/documents/{document_id}/retrieve` gated by Bearer JWT auth and per-session Redis rate limiting, mapping domain errors to `404`/`409`/`503`.
- `tests/unit/{test_reranker.py,test_hydration.py,test_retrieval_api.py}` & `tests/integration/test_hybrid_retrieval.py`: Tested FlashRank thread offloading & ONNX scoring, parent-child deduplication, endpoint auth/error mapping, and live Neon Postgres+`pgvector` RRF + hydration + reranking + session isolation.

### 3. Python / AI Engineering Concepts Applied
- **Two-Stage Hybrid Retrieval (Bi-Encoder + BM25 RRF -> Cross-Encoder):** Combines dense semantic recall (`pgvector` HNSW cosine distance) and exact-token recall (`tsvector` GIN `ts_rank_cd`) via `1 / (rrf_k + rank)` fusion, then refines top candidates with an ONNX cross-encoder (`ms-marco-MiniLM-L-12-v2`).
- **Event-Loop Protection (`asyncio.to_thread` + Double-Checked Locking):** Offloads CPU-bound ONNX tokenization/inference to a worker thread and serializes first-time model initialization safely across concurrent requests.
- **Explicit Rank Telemetry (`raw_rank` vs `final_rank`):** Preserves both pre-rerank RRF rank and post-rerank rank alongside per-stage latencies (`embed_ms`, `db_search_ms`, `rerank_ms`, `total_ms`) for downstream Arena inspection in Milestones 5–6.

### 4. Verification Steps
```bash
# Static analysis, formatting, and strict typing
uv run ruff check .
uv run ruff format --check .
uv run mypy .

# Full test suite (57 tests: unit + live Neon Postgres+pgvector integration tests)
uv run pytest -v
```

### 5. Agent's Critical Reflection & Trade-offs
- **`asyncpg` Vector Parameter Binding in Raw SQL CTEs:** Raw SQL `text()` requires `CAST(:query_vec AS vector)` paired with `bindparam("query_vec", type_=Vector(dims))` because `asyncpg` otherwise receives a plain string parameter without `pgvector`'s SQLAlchemy Core `bind_expression`. Keeping the CTE in raw SQL gives full control over `FULL OUTER JOIN` + `ROW_NUMBER()` RRF scoring at the cost of verifying SQL syntax via live Postgres integration tests rather than SQLite mocks.
- **[Resolved — M8A] Lexical Query Strictness (`websearch_to_tsquery`):** `websearch_to_tsquery('english', :query_text)` treats multi-word queries as logical `AND` across stemmed tokens, which ensures high lexical precision when terms match but yields `0` sparse candidates on long natural-language questions containing rare extra words. Dense vector search still guarantees recall via `FULL OUTER JOIN`, while an `OR`-relaxed fallback query could boost sparse recall further if needed.
- **[Resolved — M7] Runtime Model Download on First Cold Rerank:** Until Milestone 7's `Dockerfile` pre-bakes `ms-marco-MiniLM-L-12-v2` into `FLASHRANK_CACHE_DIR`, the very first `FlashRankReranker` call downloads ~21.6 MB from Hugging Face into `.cache/flashrank`.

### 6. Future Improvements
- **[Done — M8A] Configurable Lexical Query Mode / Synonym Fallback:** Optionally fall back to `OR`-joined `tsquery` tokens when strict `websearch_to_tsquery` returns zero sparse hits on verbose user questions.
- **[Done — M7 / Hardening Batch 1] Pre-Warming Hook & Rerank Timeout Guard:** Add an optional async startup pre-warm in non-test environments and a bounded `asyncio.timeout` around reranking that gracefully degrades to RRF ordering if CPU load spikes.
- **[Done — M6 / M8] Per-Stage Token/Candidate Observability Spans:** Wrap `embed_query`, `_execute_rrf_query`, and `rerank` in child Langfuse spans during Milestone 6.

---

## Milestone 4: LangGraph Ingestion Profiler Agent (HITL), Demo Seed & Frontend Shell (Part 1)

### 1. Milestone Goal & Architecture Decisions
- **Goal:** Deliver the complete document ingestion and strategy selection experience across backend and frontend: zero-LLM-cost structural document analyzer, initial `GeminiProvider` structured-output client, LangGraph `StateGraph` Profiler Agent with `AsyncPostgresSaver` and `interrupt()` HITL approval, document/index REST endpoints, an idempotent 3-document demo seeder, and the React 19 + TypeScript + Tailwind v4 frontend shell with Passcode Login Gate, fracturing `ChunkMe` logo, and the Left Pane.
- **Two-Stage Indexing Refactor (`process_index` + `start_background_indexing_for_index`):** Splitting `DocumentIndex` row creation (`get_or_create_index`) from background execution (`process_index(index_id=...)`) ensures that when the Profiler's `enqueue_indexing_job` node or `POST /documents/{id}/indexes` commits a `pending` row and schedules an `asyncio` background task, the worker executes immediately instead of treating the `pending` row as an already-active duplicate.
- **Flat Gemini Structured-Output Schema + Discriminated-Union Adapter:** Gemini's `response_schema` JSON Schema mode avoids `anyOf` discriminated-union edge cases when given a flat `_ProfilerLLMOutput` Pydantic model. `_llm_output_to_recommendation()` clamps and validates all parameters into the strict `ChunkingConfig` discriminated union, with automatic heuristic fallback (`DocumentStructureAnalyzer.recommend_heuristic`) if `GEMINI_API_KEY` is missing or the LLM fails.
- **Neon-Safe `AsyncPostgresSaver` Pooling:** `main.py` initializes `AsyncConnectionPool[AsyncConnection[DictRow]]` with `open=False`, `autocommit=True`, `prepare_threshold=0`, and `row_factory=dict_row`, opening the pool and calling `await checkpointer.setup()` during FastAPI lifespan.

### 2. Key Files & Code Walkthrough
- `pyproject.toml`, `src/chunk_me/core/config.py`, `.env.example`: Added `langgraph`, `langgraph-checkpoint-postgres`, `psycopg[binary,pool]`, `python-multipart`, plus `profiler_model`, `llm_timeout_seconds`, and `session_document_ttl_hours`.
- `src/chunk_me/schemas/{documents.py,profiler.py,__init__.py}`: Added `DocumentFeatures`, `ProfilerRecommendation`, `ApproveIndexRequest`, `CreateIndexRequest`, `UploadDocumentResponse`, and typed `IndexJobStatus.config` as `ChunkingConfig`.
- `src/chunk_me/services/analyzer.py`: Implemented `DocumentStructureAnalyzer` extracting token/word/paragraph counts, fence-aware ATX header density, code/table ratios, list items, and compact `sample_excerpts` (`<=300` chars), plus deterministic heuristic recommendations.
- `src/chunk_me/services/llm/{__init__.py,base.py,gemini.py}`: Added `LLMProvider` Protocol, `LLMResult[T]`, `ModelSpec`, `LLMChunk`, and `GeminiProvider.generate_structured` with `asyncio.timeout` and `tenacity` exponential jitter retries.
- `src/chunk_me/services/indexing.py`: Added `process_index()` and `start_background_indexing_for_index()` while keeping `index_document()` backwards compatible.
- `src/chunk_me/agents/{__init__.py,profiler.py}`: Built the 4-node `StateGraph` (`extract_features -> recommend_config -> human_approval [interrupt()] -> enqueue_indexing_job`) and `ProfilerAgent` (`start_profile`, `approve_and_enqueue` via `Command(resume=...)`).
- `src/chunk_me/api/v1/{documents.py,indexes.py,router.py}` & `src/chunk_me/main.py`: Mounted `/api/v1/documents/{upload, list, get, delete, approve, indexes}` and `/api/v1/indexes/{index_id}` with session isolation and read-only `403` protection for `is_demo=True` documents.
- `scripts/seed_demo.py`: Idempotently seeds 3 read-only demo Markdown docs (`rfc-hybrid-rag-architecture.md`, `chunkme-api-reference.md`, `rag-evaluation-handbook.md`), each indexed across 2 contrasting strategies.
- `tests/unit/{test_analyzer.py,test_profiler_agent.py,test_documents_api.py}` & `tests/integration/test_profiler_postgres.py`: Unit tests for analyzer, LangGraph `interrupt()`/`Command(resume=...)`, API auth/immutability, and live Neon Postgres `AsyncPostgresSaver` checkpoint persistence across agent instances.
- `frontend/`: Scaffolded Vite + React 19 + TypeScript (`strict: true`) + Tailwind CSS v4 + `lucide-react`, implementing [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts), [client.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/client.ts), [Header.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/Header.tsx), [LoginGate.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/LoginGate.tsx), [LeftPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/LeftPane.tsx) (`DocumentSelector`, `UploadDropzone`, `ProfilerCard`, `StrategyForm`, `IndexList`), and [App.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/App.tsx).

### 3. Python / AI Engineering Concepts Applied
- **LangGraph Durable HITL Checkpointing (`interrupt()` + `Command(resume=...)`):** Persists graph state in PostgreSQL across the HTTP request boundary between `POST /documents/upload` and `POST /documents/{id}/approve`.
- **Zero-Cost Pre-LLM Structural Profiling:** Computes structural metrics and bounded excerpts locally before invoking Gemini Flash, avoiding full-document prompt token costs during ingestion profiling.
- **Strict Backend-Frontend Discriminated Union Parity:** Mirrors Python `ChunkingConfig` variants (`recursive`, `parent_child`, `semantic`, `markdown`) 1-to-1 in TypeScript with exhaustive `switch` form rendering and client-side invariant validation.

### 4. Verification Steps
```bash
# Backend static analysis, formatting, strict typing, and test suite (64 tests)
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v

# Seed 3 demo documents x 2 strategies idempotently against Neon Postgres + Gemini
uv run python scripts/seed_demo.py
uv run python scripts/seed_demo.py

# Frontend strict TypeScript check + Vite production bundle
cd frontend && npm install && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **In-Process Background Tasks (`asyncio.create_task`):** `start_background_indexing_for_index` tracks background tasks inside `IndexingService._active_tasks` on the FastAPI process. This keeps the `$0/mo` single-container footprint lean, though a container restart mid-indexing would leave an index stuck in `running` until retried or reset.
- **[Resolved — Hardening Batch 1 / IMP-10] Recommending Config Only on Upload:** The `ProfilerCard` displays the live `recommendation` returned from `POST /documents/upload` (held in client state while awaiting approval), whereas reloading the page mid-approval still shows extracted `features` and the pending HITL `StrategyForm` (defaulting parameters if client recommendation state was cleared) because `Document` stores `features` and `profiler_thread_id` rather than a duplicate `recommendation` JSON column.
- **Unmocked Seeding Dependency on `GEMINI_API_KEY`:** `scripts/seed_demo.py` requires a configured `GEMINI_API_KEY` to generate the 768-dim demo chunk embeddings; once seeded, the 3 demo documents remain in Postgres across sessions without re-embedding.

### 6. Future Improvements
- **[Done — Hardening Batch 1 / IMP-10] Persist `recommendation` or Fetch Pending Interrupt State:** Expose `GET /api/v1/documents/{id}/profiler` reading the checkpointed LangGraph state (`graph.aget_state(...)`) so a browser refresh mid-HITL restores the exact AI reasoning and suggested parameters.
- **[Done — POST /api/v1/indexes/{id}/retry & IndexList.tsx] Upload Cancel / Retry Recovery:** Add an explicit retry trigger on `failed` `DocumentIndex` cards in `IndexList.tsx`.
- **Frontend Unit & E2E Tests:** Add Vitest / Playwright coverage for `StrategyForm` validation, HITL approval flow, and `IndexList` progress polling.

---

## Milestone 5: Dual-Mode Parallel Arena, Multiplexed SSE & Chat UI (Part 2)

### 1. Milestone Goal & Architecture Decisions
- **Goal:** Deliver the side-by-side **Dual-Mode Arena** (`Model A vs B` and `Strategy A vs B`) with concurrent `asyncio.TaskGroup` token streaming over a single multiplexed `POST /api/v1/arena/stream` SSE endpoint, exact TTFT/latency/token/USD cost tracking, PostgreSQL `ArenaRun` persistence, and the React Center Arena Pane with native `fetch()` `ReadableStream` SSE parsing and clickable `[n]` citations.
- **Session-Isolated Parallel Retrievals (`strategy_comparison`):** SQLAlchemy `AsyncSession` is not safe for concurrent operations across tasks, so `strategy_comparison` spawns two `asyncio.TaskGroup` tasks that each open their own `async with self._session_factory() as session:` when retrieving Index A and Index B in parallel.
- **Per-Side Error Isolation Inside `asyncio.TaskGroup`:** `_stream_side` catches provider/network/API-key errors locally, emits `event: error` (`side: "a" | "b"`) and `event: metrics` with `error` populated, and returns cleanly so an upstream failure on Side A never cancels Side B inside the `TaskGroup`.
- **Pre-Stream Validation (`404`/`409`) Before SSE Headers Flush:** `POST /api/v1/arena/stream` runs `validate_indexes()` before returning `StreamingResponse`, ensuring unauthorized, missing, or non-`ready` indexes fail with standard HTTP `404`/`409` JSON responses rather than mid-stream errors.
- **Native `fetch()` + `ReadableStream` SSE Client:** Browser `EventSource` cannot send `POST` bodies or `Authorization: Bearer <token>` headers (required for HF Spaces iframe compatibility), so `useArenaStream.ts` streams via `fetch()` + `ReadableStream` + `AbortController`.

### 2. Key Files & Code Walkthrough
- `pyproject.toml`, `src/chunk_me/core/config.py`, `.env.example`: Added `openai>=1.58` and OpenRouter/Arena settings (`openrouter_base_url`, `openrouter_site_url`, `openrouter_app_name`, `arena_llm_concurrency`, `arena_stream_timeout_seconds`).
- `src/chunk_me/services/llm/{base.py,catalog.py,gemini.py,openrouter.py,__init__.py}`: Added `LLMStreamEvent`, `StreamingLLMProvider` Protocol, curated `MODEL_CATALOG` + `calculate_cost_usd()` + `is_model_available()`, `GeminiProvider.stream()` (`generate_content_stream` with safe candidate/part extraction), and `OpenRouterProvider.stream()` (`AsyncOpenAI` with `stream_options={"include_usage": True}`).
- `src/chunk_me/schemas/{arena.py,__init__.py}`: Added `ModelCatalogItem`, `ArenaStreamRequest` (mode-specific validation against `MODEL_CATALOG`), `SideMetrics`, `RetrievalSnapshot`, and `ArenaRunRead`.
- `src/chunk_me/services/{arena.py,retrieval.py}`: Added `ensure_index_ready()` on `HybridRetrievalService`, `build_grounded_rag_prompt()` enforcing `[1]`, `[2]` citations, and `ArenaService` coordinating retrieval, `asyncio.Semaphore`-bounded concurrent streaming via `asyncio.TaskGroup` + `asyncio.Queue`, token fallback via `count_tokens()`, cost calculation, and `ArenaRun` persistence.
- `src/chunk_me/api/v1/{arena.py,router.py}` & `src/chunk_me/main.py`: Mounted `GET /api/v1/models`, `GET /api/v1/arena/runs`, and `POST /api/v1/arena/stream` (per-session rate-limited), and wired `OpenRouterProvider`, `HybridRetrievalService`, and `ArenaService` into FastAPI lifespan.
- `tests/unit/test_arena.py`: Tested `ArenaStreamRequest` invariants, `OpenRouterProvider` final `choices=[]` usage chunk handling, `model_comparison` (1 shared retrieval + interleaved deltas + persisted `ArenaRun`), `strategy_comparison` (2 parallel retrievals + per-side error isolation), and HTTP route auth/404/409/SSE responses.
- `frontend/`: Added `react-markdown` + `remark-gfm`, mirrored Arena schemas in [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts) & [client.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/client.ts), and built [useArenaStream.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/useArenaStream.ts), [ArenaControls.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/ArenaControls.tsx), [StreamColumn.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/StreamColumn.tsx), [ArenaRunCard.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/ArenaRunCard.tsx), [CenterArenaPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/CenterArenaPane.tsx), and citation-preview wiring in [App.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/App.tsx).

### 3. Python / AI Engineering Concepts Applied
- **Multiplexed Dual-Stream SSE (`asyncio.TaskGroup` + `asyncio.Queue`):** Streams two heterogeneous providers (Gemini native SDK + OpenRouter OpenAI-compatible SDK) concurrently over one HTTP response without blocking either side.
- **Per-1M Token Cost & TTFT Accounting:** Captures `perf_counter()` latency to the first non-empty delta token, total wall latency, provider-reported token counts (with deterministic `tiktoken` fallback), and catalog USD cost calculation.
- **Zero-Cookie Streaming Client (`fetch` + `ReadableStream`):** Parses incremental UTF-8 SSE frames across arbitrary TCP chunk boundaries while supporting JWT `Authorization` headers and clean `AbortController` cancellation.

### 4. Verification Steps
```bash
# Backend static analysis, formatting, strict typing, and test suite (69 tests)
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v

# Frontend TypeScript check + Vite production bundle
npm --prefix frontend run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Client-Side Stream Abort Behavior:** Clicking **Stop** triggers `AbortController.abort()` on the browser `fetch()`, which cancels the server generator cleanly via FastAPI disconnect, though any partially streamed run cancelled mid-flight is not persisted to `arena_runs` (persisted only once `_coordinate()` completes `streams_done`).
- **Pre-Stream Retries Only (`AsyncRetrying`):** Retrying transient `429`/`5xx` errors happens when opening `generate_content_stream` / `chat.completions.create`, before the first delta is emitted; once tokens start streaming to the browser, mid-stream errors are emitted immediately as a side-scoped `error` event rather than replaying duplicate tokens.
- **[Resolved — M6 / M8] Minimal Right Pane Citation Preview:** Clicking `[n]` in Milestone 5 opens an inline chunk drawer and previews the cited chunk in the Right Pane shell; full latency waterfalls, rank-shift inspection, and live LLM-as-a-Judge verdicts are intentionally deferred to Milestone 6.

### 6. Future Improvements
- **Mid-Stream Partial Persistence on Disconnect:** Optionally persist partial `ArenaRun` outputs marked `cancelled` if a user stops a slow run mid-stream.
- **[Done — M8B] Custom Model Parameters UI:** Expose temperature and max-tokens controls in `ArenaControls.tsx` for deeper model-behavior comparisons.
- **[Done — M6] Citation Verification Highlighting:** Color-code `[n]` pills green vs. red once Milestone 6's programmatic citation validator evaluates bounds and groundedness.


---

## Milestone 6: Observability (Langfuse), Live & Offline Evals & Telemetry UI (Part 3)

### 1. Milestone Goal & Architecture Decisions
- **Goal:** Instrument the full AI lifecycle with **Langfuse** tracing, add fast live **LLM-as-a-Judge** + programmatic `[n]` citation auditing streamed over SSE (`event: eval_result`), build an offline **`DeepEval`** golden-dataset `pytest` suite (`@pytest.mark.eval`), and implement the full **Right Telemetry Pane** with click-to-highlight citation sync.
- **Typed No-Op Langfuse Adapter (`observability/langfuse_client.py`):** Wraps Langfuse v5 OpenTelemetry traces (`start_observation`, `propagate_attributes`, `create_score`, `flush`, `shutdown`) behind `ObservabilityClient`, `TraceHandle`, and `SpanHandle` so when `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` are unset (local offline tests), all calls become zero-overhead no-ops and network/exporter exceptions never affect user requests.
- **Two-Layer Live Arena Evaluation (`services/evaluator.py`):** Runs deterministic regex citation auditing (`check_citations`) before calling `GeminiProvider.generate_structured(..., model=settings.judge_model)` inside a strict `eval_timeout_seconds` timeout. Programmatic bounds checking caps `citation_accuracy` when answers include hallucinated out-of-range indices (e.g., `[99]`) or omit `[n]` citations, and a deterministic fallback guarantees `eval_result` never blocks stream completion if the judge LLM fails or times out.
- **Gated Offline `DeepEval` Suite (`--run-evals`):** Keeps `deepeval` strictly in `--dev` dependencies and gates `tests/evals/test_rag_golden.py` behind `@pytest.mark.eval` + `--run-evals` in `tests/conftest.py` so default `uv run pytest` stays fast and free of live LLM calls.

### 2. Key Files & Code Walkthrough
- `pyproject.toml` & `src/chunk_me/core/config.py`: Added `langfuse>=3.0` (runtime), `deepeval>=2.0` (`--dev`), pytest `eval` marker, and `judge_model` / `eval_timeout_seconds` settings.
- `src/chunk_me/schemas/{evals.py,arena.py}`: Added `CitationCheckResult`, `SideEvalScore`, `ArenaEvalResult`, and typed `ArenaRunRead.eval_result` + `langfuse_trace_id`.
- `src/chunk_me/observability/{__init__.py,langfuse_client.py}`: Implemented `ObservabilityClient`, `TraceHandle`, and `SpanHandle` for root traces, concurrent child spans/generations, and Langfuse score ingestion.
- `src/chunk_me/services/evaluator.py`: Implemented `check_citations()` (code-fence-aware `[n]` & `[n, m]` extraction) and `ArenaEvaluator.evaluate_run()` (parallel-ready fast structured judge + failure/fallback rules).
- `src/chunk_me/services/arena.py`, `src/chunk_me/agents/profiler.py`, `src/chunk_me/main.py`: Instrumented LangGraph Profiler nodes, Arena retrieval/generation/judge spans, Langfuse trace scores (`faithfulness_{a,b}`, `relevancy_{a,b}`, `citation_accuracy_{a,b}`, categorical `winner`), live `eval_result` SSE emission on both initial runs and single-side retries, and graceful `observability.shutdown()`.
- `tests/`: Added `tests/unit/test_evaluator.py`, live SSE eval + trace score assertions in `tests/unit/test_arena.py`, `--run-evals` gating in `tests/conftest.py`, and the 9-case `tests/evals/golden_dataset.json` + DeepEval test in `tests/evals/test_rag_golden.py` using a custom `_GeminiDeepEvalJudge(DeepEvalBaseLLM)`.
- `frontend/src/`: Updated `types.ts`, `useArenaStream.ts`, `ArenaRunCard.tsx`, `CenterArenaPane.tsx`, and `App.tsx`, and added [RightTelemetryPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/RightTelemetryPane.tsx), [EvalVerdictCard.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/EvalVerdictCard.tsx), [LatencyBreakdown.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/LatencyBreakdown.tsx), [ChunksInspector.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/ChunksInspector.tsx), and [SessionBenchmarks.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/SessionBenchmarks.tsx) with citation click-to-highlight scroll sync.

### 3. Python / AI Engineering Concepts Applied
- **OpenTelemetry Context Propagation for Concurrent Spans:** Attaches root trace session/tag attributes via `propagate_attributes(...)` and spawns explicit child `LangfuseObservationWrapper` spans across `asyncio.TaskGroup` workers so Side A/B generations and parallel strategy retrievals never interleave across contexts.
- **Hybrid Programmatic + LLM-as-a-Judge Verification:** Combines deterministic syntax/bounds checks with structured LLM evaluation so out-of-range citations cannot be masked by lenient judge scores.
- **DeepEval `DeepEvalBaseLLM` Adapter:** Bridges DeepEval `FaithfulnessMetric`, `AnswerRelevancyMetric`, and `ContextualPrecisionMetric` directly onto `GeminiProvider.generate_structured()`.

### 4. Verification Steps
```bash
# Backend lint, format, strict type checking, and offline test suite (eval tests skipped by default)
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v

# Optional live DeepEval golden-dataset suite (requires GEMINI_API_KEY + seeded Postgres)
# Free-tier RPM-safe 3-case smoke run (1 per demo doc)
uv run pytest --run-evals --eval-limit=3 -m eval -v
# Full 9-case suite (auto-paced at --eval-rpm=14.0 with 429 retry-delay backoff)
uv run pytest --run-evals -m eval -v

# Frontend TypeScript check + Vite production build
npm --prefix frontend run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Post-Stream Synchronous Judge Before `done`:** Running `ArenaEvaluator.evaluate_run()` sequentially after `streams_done` keeps the multiplexed SSE connection simple and guarantees `ArenaRun.eval_result` is persisted before `done` fires, at the cost of holding the SSE connection open an extra ~1–2s while Gemini Flash grades both answers.
- **[Resolved — Batch 2 / IMP-16] Session Benchmarks Scoped to Loaded History:** `SessionBenchmarks.tsx` aggregates across the runs currently loaded in `CenterArenaPane` rather than adding a separate SQL aggregation endpoint; if a session has 50+ historical runs across older pages, only loaded pages are reflected until scrolled.
- **Synchronous `langfuse` OTel SDK:** `ObservabilityClient` calls the standard Langfuse OTel wrapper methods directly in-process; OTel batches spans in a background thread so request latency stays near zero, with `observability.shutdown()` flushing remaining events on app exit.

### 6. Future Improvements
- **[Done — Batch 2 / IMP-16] Server-Side Session Benchmark Endpoint:** Add `GET /api/v1/arena/benchmarks` executing SQL aggregations over `arena_runs` for full cross-session analytics regardless of pagination window.
- **[Done — M6+] Color-Coded Citation Pills in `StreamColumn.tsx`:** Style `[n]` badges green vs. rose directly inside streamed Markdown using `eval_result.side_{a,b}.citation_check.invalid_indices`.
- **[Done — Batch 2 / IMP-11] Langfuse Trace Deep-Link:** Render a direct clickable Langfuse trace URL icon in `RightTelemetryPane.tsx` using `langfuse_trace_id` when Langfuse Cloud tracing is enabled.


---

## Milestone 7: Production Hardening & $0/mo Single-Container Deployment

### 1. Milestone Goal & Architecture Decisions
Package **ChunkMe** into a hardened, single-container **$0/mo** production build targeting **Hugging Face Spaces (16GB RAM Docker Space)** and **Render free tier**, backed by **Neon Postgres (`pgvector`)** and **Upstash Redis (`rediss://`)**:
- **Three-Stage Multi-Stage `Dockerfile`:** Compiles the React 19 + Vite frontend in `node:22-alpine`, installs production-only Python dependencies in `python:3.12-slim` via `uv sync --frozen --no-dev --no-editable` (excluding `deepeval`, `pytest`, `ruff`, `mypy`), pre-bakes both **FlashRank ONNX** (`ms-marco-MiniLM-L-12-v2`) and `tiktoken` (`cl100k_base`) caches during image build so runtime boots cold with zero model downloads, and runs strictly as non-root `UID 1000` (`appuser`) on `${PORT:-7860}`.
- **Redis Daily Global Budget Circuit-Breaker (`DailyBudgetTracker`):** Protects free-tier API quotas against runaway usage by accumulating Arena generation USD spend and estimated cache-miss embedding spend into `budget:daily:{YYYY-MM-DD}` with a 48h TTL, rejecting new uploads/indexing/Arena calls with `HTTP 503` + `Retry-After` once `DAILY_BUDGET_USD_CAP` is reached, while failing open on transient Redis blips.
- **Session Upload TTL Cleanup (`SessionCleanupWorker`):** Periodically executes `DELETE FROM documents WHERE is_demo IS FALSE AND expires_at IS NOT NULL AND expires_at < NOW()` every `SESSION_CLEANUP_INTERVAL_SECONDS` (default `900s`), leveraging `ON DELETE CASCADE` to clean up expired `document_indexes`, `chunks`, and `arena_runs`.
- **Single-Origin Static SPA Serving (`SERVE_STATIC=true`):** Serves `/assets/*` and client-side SPA fallback to `index.html` directly from FastAPI while keeping `/api/v1/*` priority strict (never serving HTML for missing `/api/*` routes), blocking path traversal outside `static_dir`, setting `Referrer-Policy: strict-origin-when-cross-origin`, and omitting `X-Frame-Options: DENY` when `ALLOW_IFRAME_EMBEDDING=true`.

### 2. Key Files & Code Walkthrough
- **Runtime Hardening (`src/chunk_me/core/`):**
  - [config.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/config.py): Added `serve_static`, `static_dir`, `daily_budget_usd_cap`, `session_cleanup_interval_seconds`, `session_cleanup_enabled`, and `auto_seed_demo`; tightened `validate_production_secrets()` to require explicit `database_url`, `redis_url`, `demo_passcode` (>= 8 chars), `jwt_secret_key` (>= 32 chars), and `gemini_api_key` in `production`.
  - [budget.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/budget.py): `DailyBudgetTracker` + `require_daily_budget` FastAPI dependency enforcing `DAILY_BUDGET_USD_CAP` across Arena and Document endpoints, wired into [arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/arena.py) and [embeddings.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/embeddings.py).
  - [cleanup.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/cleanup.py): `purge_expired_session_documents` + resilient `SessionCleanupWorker` managed by FastAPI `_lifespan` in [main.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/main.py).
- **Container & Deployment Configs:**
  - [Dockerfile](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/Dockerfile), [.dockerignore](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/.dockerignore), and [scripts/entrypoint.sh](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/scripts/entrypoint.sh) running optional Alembic migrations + idempotent demo seeding before `exec uvicorn`.
  - [render.yaml](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/render.yaml), [DEPLOYMENT.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/docs/DEPLOYMENT.md), [.env.example](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/.env.example), and [README.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/README.md).
- **Unit Tests (`tests/`):**
  - Updated [conftest.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/conftest.py) (`FakeRedis` `get`/`incrbyfloat`/`expire`) and [test_config.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_config.py).
  - Added [test_budget.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_budget.py), [test_cleanup.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_cleanup.py), and [test_static_serving.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_static_serving.py).

### 3. Python / AI Engineering Concepts Applied
- **Fail-Open Circuit-Breaker vs. Fail-Closed Auth:** While production credential validation (`validate_production_secrets`) and auth fail closed, `DailyBudgetTracker` deliberately fails open on transient Redis outages so a brief cache blip does not take down the workbench while normal traffic continues respecting the daily USD ceiling.
- **Deterministic Non-Root Multi-Stage Builds:** Using `uv sync --frozen --no-dev --no-editable` + pre-baked ONNX/tiktoken caches isolates build tooling (`node`, `uv`, dev dependencies) from the runtime image (`1.08GB` total, zero `torch`/`deepeval`, `uid=1000(appuser)`).
- **Path-Traversal-Safe Static Fallback:** `_mount_static_spa` resolves candidate file paths with `Path.resolve()` and guards with `candidate.is_relative_to(static_root)` while preserving strict `/api/*` 404 boundaries.

### 4. Verification Steps
```bash
# Lint, format, strict type check, and test suite (88 passed, 1 eval skipped)
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v

# Frontend build
npm --prefix frontend run build

# Multi-stage Docker build & container verification (1.08GB, UID 1000, pre-baked caches, SPA HTTP 200)
docker build -t chunk-me:prod .
docker images chunk-me:prod --format '{{.Repository}}:{{.Tag}} {{.Size}}'
docker run --rm --entrypoint id chunk-me:prod
docker run --rm --entrypoint python chunk-me:prod -c "import importlib.util, os; assert importlib.util.find_spec('torch') is None; assert importlib.util.find_spec('deepeval') is None; assert os.listdir('/app/.cache/flashrank'); assert os.listdir('/app/.cache/tiktoken'); print('container_checks_ok')"
```

### 5. Agent's Critical Reflection & Trade-offs
- **Image Size (`1.08GB`) vs. Original `~750MB` Target:** Even with zero PyTorch and `deepeval` excluded via `--no-dev`, `pymupdf` (~150MB unpacked), `onnxruntime`, `numpy`, `psycopg[binary]`, and the pre-baked FlashRank ONNX weights push `chunk-me:prod` to `1.08GB` virtual size—well within Hugging Face Spaces' 16GB RAM / 50GB disk budget and free-tier Docker registries.
- **[Resolved — Hardening Batch 1 / IMP-08] Redis Spend Accounting Granularity:** `DailyBudgetTracker` records Arena spend once a stream settles (`_stream_side`) and embedding spend on cache misses; this keeps hot paths free of distributed locks, meaning concurrent in-flight requests right near `DAILY_BUDGET_USD_CAP` could slightly overshoot by one request batch before the `503` gate trips.
- **Standalone Background Loop:** `SessionCleanupWorker` runs per-container via `asyncio.create_task`. Since `DELETE ... WHERE expires_at < cutoff` is idempotent, running multiple replicas is safe, though multi-replica deployments could eventually move cleanup to an external cron/scheduled job.

### 6. Future Improvements
- **[Done — Hardening Batch 1 / IMP-08] Redis Advisory Pre-Reservation (`INCRBYFLOAT` Pre-Hold + Reconcile):** Reserve a conservative per-request estimate before launching `TaskGroup` streams and settle the delta afterward so high concurrency cannot overshoot the daily USD cap.
- **Multi-Architecture / Alpine Slimming & Distroless Runtime:** Evaluate multi-arch `linux/amd64` + `linux/arm64` GitHub Actions CI builds pushing directly to GHCR / Hugging Face Spaces.
- **[Done — Batch 3 / IMP-14] Admin Telemetry Usage Endpoint:** Expose `/api/v1/admin/usage` (gated by `role == "admin"`) returning today's `DailyBudgetTracker` spend and active session document count in the UI header.


---

## Milestone 8A: RAG Experiment Lab — Backend, DB Migration & Adaptive Judge Engine

### 1. Milestone Goal & Architecture Decisions
- **Goal:** Upgrade the backend ingestion, retrieval, generation, and evaluation pipelines so every RAG feature can be configured and ablated independently on Side A vs Side B (`mode="ablation"` as well as `model_comparison` and `strategy_comparison`), while eliminating silent confounders discovered in the architectural audit.
- **Additive Alembic Migration (`0002_ablation_configs.py`):** Extended `ck_arena_runs_mode_valid` to allow `'ablation'` and added nullable `config_a` / `config_b` JSONB columns on `arena_runs` so persisted history runs and `retry-side` replay retain full per-side experiment parameters with 100% backwards compatibility for existing rows.
- **Smart Retrieval Deduplication:** `ArenaService.stream_run` compares `(index_a_id, cfg_a.retrieval_key())` against `(index_b_id, cfg_b.retrieval_key())`. When identical (including prompt `context_order`), retrieval executes once (`side="shared"`); whenever retrieval parameters or indexes differ—even on the same `DocumentIndex`—both retrieval pipelines execute concurrently via `asyncio.TaskGroup`.
- **Child-First Reranking Default (`rerank_target="child"`):** Switched `parent_child` retrieval so FlashRank scores concise child chunks *before* deduplicating and hydrating to full parent passages (eliminating 512-token MiniLM parent tail truncation while preserving `rerank_target="parent"` for direct ablation).
- **Adaptive Fair Judge Rubric:** Removed the Judge's `_MAX_CHUNK_CHARS = 12_000` truncation mismatch, raised `eval_timeout_seconds` from `12.0s` to `20.0s`, prevented asymmetric LLM-vs-heuristic winners when only one side falls back (`winner="tie"` with inconclusive notice), and introduced an adaptive `55% Faithfulness / 45% Relevancy` composite (`rubric="no_citations"`) whenever `strict_citations=False` on either side.

### 2. Key Files & Code Walkthrough
- **Database & Configuration:**
  - [config.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/config.py): Increased default `eval_timeout_seconds` to `20.0`.
  - [models.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/db/models.py) & [0002_ablation_configs.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/alembic/versions/0002_ablation_configs.py): Added `config_a` / `config_b` JSONB columns and `'ablation'` mode constraint.
- **Index-Time Chunker Upgrades:**
  - [chunking.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/chunking.py): Added backwards-compatible `parent_overlap` (`ParentChildConfig`), `max_chunk_size` (`SemanticConfig`), and `contextual_prefix` across all four strategy configs.
  - [parent_child.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/chunkers/parent_child.py), [semantic.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/chunkers/semantic.py), and [indexing.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/indexing.py): Wired `parent_overlap`, recursive subdivision for oversized semantic groups, and `_apply_contextual_prefix()` prior to parent persistence and embedding.
- **Parameterized Retrieval Engine:**
  - [schemas/retrieval.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/retrieval.py), [services/retrieval.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/retrieval.py), and [api/v1/retrieval.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/retrieval.py): Added `retrieval_mode` (`hybrid_rrf`, `dense_only`, `sparse_only`), `dense_weight` / `sparse_weight`, `hydrate_parents`, `rerank_target`, `fts_mode` (`strict_with_or_fallback` / `always_or`), `fts_length_norm`, `candidate_multiplier`, `min_candidates`, and `max_context_tokens` budget cutoff.
- **Per-Side Arena & Adaptive Judge:**
  - [schemas/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/arena.py), [api/v1/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/arena.py), and [services/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/arena.py): Added `SidePipelineConfig`, `supports_temperature` on `ModelCatalogItem`, `finish_reason` on `SideMetrics`, `order_chunks_for_context()` (`relevance`, `document_order`, `lost_in_middle`), `strict_citations` / `include_metadata_headers` prompt toggles, and `retry-side` config persistence/replay.
  - [schemas/evals.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/evals.py) and [services/evaluator.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/evaluator.py): Implemented adaptive `rubric` switching, non-citation judge prompt, full-chunk context parity, and asymmetric-fallback guard.

### 3. Python / AI Engineering Concepts Applied
- **Zero-Breakage Schema Evolution:** Defaulting all new `ChunkingConfig`, `RetrieveRequest`, `ArenaStreamRequest`, and `ArenaRunRead` fields preserves existing `DocumentIndex.config_hash` digests, `ArenaRun` rows, and Milestone 4–7 API callers.
- **Child-First Cross-Encoder Reranking (`_apply_child_rerank_then_hydrate`):** Reranks child passages within FlashRank's 512-token window before deduplicating by `parent_chunk_id`, resolving the size-truncation conflict between small cross-encoders and large parent passages.
- **Token-Budget Context Parity (`_apply_context_token_budget`):** Enforces cumulative `token_count <= max_context_tokens` (while always keeping at least the top-1 chunk) so dissimilar chunking strategies can be compared under equal context volume.

### 4. Verification Steps
```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
```

### 5. Agent's Critical Reflection & Trade-offs
- **[Resolved — M16 / Issue #1] First-Child-Wins Aggregation in `parent_child`:** Deduplicating child hits by picking the top-scoring child per `parent_chunk_id` keeps attribution (`matched_excerpt`, `dense_score`, `sparse_score`) unambiguous, though it does not boost parents hit by multiple distinct child chunks.
- **In-Memory `max_context_tokens` Greedy Slice:** Token-budget capping truncates at whole-chunk boundaries after reranking (`idx == 0` always preserved), meaning a single 1,200-token parent chunk can still exceed a tight `max_context_tokens=512` budget.
- **Migration Requirement:** Existing PostgreSQL databases must run `uv run alembic upgrade head` to apply `0002_ablation_configs` before inserting `mode='ablation'` runs or reading `config_a`/`config_b`.

### 6. Future Improvements
- **[Done — M16 / Issue #1] Multi-Child Score Aggregation:** Experiment with Sum/Max/RRF bonus when multiple child chunks of the same parent match a query.
- **[Done — M26] Database Migration in CI:** Add an automated Alembic upgrade/downgrade round-trip check against `0002_ablation_configs` in integration tests.


---

## Milestone 8B: RAG Experiment Lab — Unified Frontend UI, Presets & Telemetry

### 1. Milestone Goal & Architecture Decisions
- **Goal:** Upgrade the React 19 + TypeScript frontend into a unified, low-clutter **RAG Experiment & Ablation Lab** matching Milestone 8A's backend contracts without bloating the main Arena feed.
- **Explicit 3-Mode Switcher + Single-Variable Isolation (`Configure A / B` Drawer):** Added a 3-mode segmented switcher (`Model A vs B`, `Strategy A vs B`, `Pipeline Ablation`) alongside Side A and Side B summary cards, clickable active-diff pills, and a collapsible `PipelineConfigDrawer` that structurally locks baseline variables per mode (shared chunking index + shared pipeline in `model_comparison`, shared model + shared pipeline in `strategy_comparison`, and shared model + shared chunking index in `ablation`), matching `ArenaStreamRequest` invariants without allowing confounded setups.
- **Mode-Aware Dispatch & Helpers:** `CenterArenaPane` enforces mode invariants on every mode switch, index/model/config change, preset click, and submit payload, while `resolveArenaMode()` cleanly maps identical custom pipeline configs to `model_comparison` / `strategy_comparison` and per-side pipeline differences to `ablation`.
- **Dual-Retrieval Telemetry & Adaptive Verdict Parity:** Updated `ArenaRunCard`, `LatencyBreakdown`, and `ChunksInspector` to check `retrieval_b !== null` rather than `mode === "strategy_comparison"`, so `ablation` runs with differing retrieval configs expose both retrieval waterfalls, Side A/B chunk tabs, diff pills, `Truncated` stream warnings, `55/45 rubric` badges, and `Inconclusive` fallback badges.

### 2. Key Files & Code Walkthrough
- **Types & Pipeline Helpers:**
  - [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts): Added `SidePipelineConfig`, `ArenaMode` (`"ablation"`), `RetrievalMode`, `FtsMode`, `RerankTarget`, `ContextOrder`, `EvalRubric`, `supports_temperature`, `finish_reason`, `context_tokens`, and `config_a` / `config_b` fields.
  - [pipelineConfig.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/utils/pipelineConfig.ts): Defaults, deep equality, diff/customization pill generators (`describePipelineDiffs`, `describeActiveCustomizations`), and `resolveArenaMode()`.
- **Index-Time Strategy Upgrades:**
  - [StrategyForm.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/StrategyForm.tsx) & [IndexList.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/IndexList.tsx): Added `Parent Overlap`, optional Semantic `Max Size`, and `Contextual Prefix` toggle with validation and summary display.
- **Arena Experiment Controls & Feed:**
  - [PipelineConfigDrawer.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/PipelineConfigDrawer.tsx), [ArenaControls.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/ArenaControls.tsx), [CenterArenaPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/CenterArenaPane.tsx), & [useArenaStream.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/useArenaStream.ts): Wired all 6 presets, per-side `SidePipelineConfig` state, `supports_temperature` disabled hints, and `config_a`/`config_b` SSE payload hydration.
  - [StreamColumn.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/StreamColumn.tsx) & [ArenaRunCard.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/ArenaRunCard.tsx): Fixed `\d{1,3}` citation linkifier regex, added `Truncated` badge on `finish_reason`, added `Pipeline Ablation` badge, and rendered per-run config diff pills.
- **Right Telemetry & Verdict Cards:**
  - [RightTelemetryPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/RightTelemetryPane.tsx), [LatencyBreakdown.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/LatencyBreakdown.tsx), [ChunksInspector.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/ChunksInspector.tsx), & [EvalVerdictCard.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/EvalVerdictCard.tsx): Enabled dual-retrieval waterfalls and Side A/B chunk inspection for `ablation` runs, suppressed false missing-citation warnings when `strict_citations=false`, and added `55/45 rubric` + `Inconclusive` verdict badges.

### 3. Frontend Engineering Concepts Applied
- **Strict TypeScript Schema Parity:** Kept `frontend/src/api/types.ts` 1:1 with backend Pydantic v2 schemas under `tsc -b` strict checking.
- **Progressive Disclosure UX:** Surfaced 1-click presets and concise diff pills in the main Arena header while tucking 18 per-side parameters into a collapsible drawer (and advanced RRF/FTS weights inside a secondary toggle) so the comparison feed remains spacious.

### 4. Verification Steps
```bash
cd frontend && npm run build
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
```

### 5. Agent's Critical Reflection & Trade-offs
- **Client-Side `SidePipelineConfig` State Without URL/LocalStorage Persistence:** Active preset and `configA`/`configB` reset to defaults on full page reload (`"Models A vs B"`), while historical runs preserve and display their own `config_a`/`config_b` pills.
- **No Frontend Component Test Harness:** Verification relies on TypeScript `tsc -b` strict type-checking + Vite production bundling (`npm run build`) rather than Vitest/Playwright UI specs in this milestone.

### 6. Future Improvements
- **[Done — ArenaRunCard.tsx] Load Config from History Card ("Re-run with these settings"):** One click on any past `ArenaRunCard` to populate `ArenaControls` with that run's `index_{a,b}_id`, `model_{a,b}`, and `config_{a,b}`.
- **Playwright E2E Suite:** Automate end-to-end browser verification of preset switching, drawer edits, and dual-waterfall telemetry rendering.


---

## Post-Milestone Hardening Batch 1 (`IMP-06`, `IMP-07`, `IMP-08`, `IMP-10`)

### 1. Architectural Decisions & Trade-offs
- **`IMP-06` Trusted Proxy CIDR Validation:** Added `TRUSTED_PROXY_CIDRS` (`NoDecode` JSON/CSV list defaulting to loopback + RFC1918 CIDRs) in `Settings`, scoped `entrypoint.sh` `--forwarded-allow-ips` via `FORWARDED_ALLOW_IPS`, and updated `_client_ip_from_request` to trust `X-Forwarded-For` only from matching proxy peers while walking right-to-left to reject client-prepended spoofed IPs.
- **`IMP-07` Degraded-Mode Rate Limiting:** Added a bounded (`max_keys=4096`) process-local `InMemorySlidingWindowRateLimiter` fallback for non-LLM routes (`auth_login`, `sse_demo`, `retrieve`) emitting `X-RateLimit-Degraded: memory` during Redis blips, while keeping expensive LLM/embedding routes (`arena`, `upload`, `index`) fail-closed (`503`) to prevent unthrottled AI spend.
- **`IMP-08` Atomic Budget Pre-Hold & Reconciliation:** Implemented `_RESERVE_BUDGET_LUA` and `_RECONCILE_BUDGET_LUA` on `DailyBudgetTracker` so `ArenaService._stream_side` and `GeminiEmbeddingService.embed_texts` pre-reserve conservative USD holds before calling providers and reconcile `(actual - reserved)` in `finally` (releasing holds on failure or cancellation and clamping at `0.0`).
- **`IMP-10` Live Redis Integration Coverage:** Extended `FakeRedis.eval` for offline unit tests, added [test_redis_rate_limit_budget.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/integration/test_redis_rate_limit_budget.py) to test real Redis Lua scripts, and added a `redis:7-alpine` service to [.github/workflows/ci.yml](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/.github/workflows/ci.yml).

### 2. File Structure & Data Flow Walkthrough
- **Rate Limiting & Proxy Extraction:** [config.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/config.py), [rate_limit.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/rate_limit.py), [arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/arena.py), [documents.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/documents.py), [indexes.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/indexes.py), [main.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/main.py), and [entrypoint.sh](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/scripts/entrypoint.sh).
- **Budget Pre-Reservation & Settlement:** [budget.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/budget.py), [services/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/arena.py), and [embeddings.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/embeddings.py).
- **Tests & CI:** [conftest.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/conftest.py), [test_config.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_config.py), [test_rate_limit.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_rate_limit.py), [test_budget.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_budget.py), [test_redis_rate_limit_budget.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/integration/test_redis_rate_limit_budget.py), and [.github/workflows/ci.yml](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/.github/workflows/ci.yml).

### 3. Applied Python & Backend Patterns
- **Atomic Redis Lua Scripts:** Both sliding-window rate checks and budget check-hold-reconcile run atomically server-side in Redis (`EVAL`), eliminating check-then-act race conditions across concurrent async tasks.
- **Exception-Safe Resource Settlement:** Pre-holds are paired with `try/finally` reconciliation on the exact reserved UTC date key (`reservation.key`), preventing midnight rollover leaks or orphaned holds on stream failure.

### 4. Verification Steps
```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **In-Memory Fallback Scope:** `InMemorySlidingWindowRateLimiter` is intentionally per-process (`app.state`) and bounded (`max_keys=4096`), which suits single-container `$0/mo` deployments; multi-replica deployments will still treat Redis as the single authoritative limiter.
- **Judge Cost Exclusion:** `ArenaEvaluator` judge calls remain outside `DailyBudgetTracker` pre-holds (consistent with prior `record_spend` coverage of generation and embeddings).

### 6. Future Improvements
- **[Partially Done — IMP-11, IMP-16, IMP-12, IMP-14 done; IMP-09 planned in M21] Batch 2 & Batch 3 Improvements:** Implement `IMP-11` (Langfuse trace link), `IMP-16` (server-side SQL benchmarks), `IMP-12` (`--factory`), `IMP-14` (`/api/v1/admin/usage`), and `IMP-09` (Vitest/Playwright frontend tests).


---

## Post-Milestone Observability & Analytics Batch 2 (`IMP-11`, `IMP-16`)

### 1. Architectural Decisions & Trade-offs
- **`IMP-11` Langfuse Trace Deep-Link:** Added optional `langfuse_project_id` in `Settings` and `build_langfuse_trace_url()` in `observability/langfuse_client.py` (using `/project/{project_id}/traces/{trace_id}` when `project_id` is configured and `/trace/{trace_id}` otherwise). Emitted `langfuse_trace_url` both on persisted `GET /api/v1/arena/runs` payloads and on live `done` SSE events, and rendered a compact Copy + `Open in Langfuse` bar in `RightTelemetryPane.tsx`.
- **`IMP-16` Mode-Aware Server-Side SQL Benchmarks:** Added `GET /api/v1/arena/benchmarks` (`_query_arena_benchmarks`) aggregating all persisted session runs directly in PostgreSQL (`arena_runs` joined with `documents` for session/demo isolation). Separated **Model Leaderboard** (`mode = 'model_comparison'`) and **Strategy Leaderboard** (`mode = 'strategy_comparison'`) so shared models in `strategy_comparison` or `ablation` runs are never double-counted, while **Session Overview** counts all runs and total USD spend across all three modes.

### 2. File Structure & Data Flow Walkthrough
- **Langfuse URL Hydration:** [config.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/config.py), [langfuse_client.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/observability/langfuse_client.py), [observability/__init__.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/observability/__init__.py), [services/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/arena.py), [useArenaStream.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/useArenaStream.ts), and [RightTelemetryPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/RightTelemetryPane.tsx).
- **SQL Benchmarks API & UI:** [schemas/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/arena.py), [api/v1/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/arena.py), [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts), [client.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/client.ts), [App.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/App.tsx), and [SessionBenchmarks.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/SessionBenchmarks.tsx).
- **Tests & Roadmap:** [test_evaluator.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_evaluator.py), [test_arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_arena.py), [test_arena_benchmarks_db.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/integration/test_arena_benchmarks_db.py), and [IMPROVEMENTS.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/docs/IMPROVEMENTS.md).

### 3. Applied Python & Frontend Patterns
- **Single Parameterized SQL Leaderboard Builder:** `_build_leaderboard_sql()` shares one `UNION ALL` CTE query structure across both `model_comparison` and `strategy_comparison` leaderboards with explicit Python numeric casting for `mypy --strict`.
- **Stale-Free Benchmarks Refresh Key:** `RightTelemetryPane` passes a deterministic `refreshKey` derived from run count, latest run ID, eval timing, and `evaluating` state so `SessionBenchmarks` automatically refreshes after live runs or history clears without redundant polling.

### 4. Verification Steps
```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Per-Document Session Scope:** `GET /api/v1/arena/benchmarks` scopes aggregates to `(document_id, session_id)`, matching the document-centric Arena history feed rather than cross-document global leaderboards.
- **`LANGFUSE_PROJECT_ID` Optionality:** Without `LANGFUSE_PROJECT_ID` set, `/trace/{id}` relies on Langfuse's legacy redirect; setting `LANGFUSE_PROJECT_ID` produces direct `/project/{id}/traces/{id}` URLs.

### 6. Future Improvements
- **[Partially Done — IMP-12, IMP-14 done; IMP-09 planned in M21] Batch 3 Ops Polish & Tests:** Implement `IMP-12` (lazy ASGI `--factory`), `IMP-14` (`GET /api/v1/admin/usage`), and `IMP-09` (Vitest + Playwright E2E suite).


---

## Post-Milestone Ops Polish Batch 3 (`IMP-12`, `IMP-14`)

### 1. Architectural Decisions & Trade-offs
- **`IMP-12` Lazy ASGI Factory:** Removed module-level `app = create_app()` in `chunk_me.main` and switched `run()`, `scripts/entrypoint.sh`, and `README.md` to Uvicorn's `--factory` (`chunk_me.main:create_app`) so importing `chunk_me.main` in tooling or tests never triggers eager `Settings()` loading or logger initialization.
- **`IMP-14` Admin Usage Telemetry (`GET /api/v1/admin/usage`):** Added `require_admin_session` (strict `403` for `demo` role) and `GET /api/v1/admin/usage` returning live Redis `DailyBudgetTracker` status alongside PostgreSQL active non-demo session document, distinct active session, demo document, and total Arena run counts. Surfaced a compact click-to-refresh spend/docs pill in `Header.tsx` strictly for `admin` sessions.

### 2. File Structure & Data Flow Walkthrough
- **Lazy Factory:** [main.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/main.py), [entrypoint.sh](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/scripts/entrypoint.sh), and [README.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/README.md).
- **Admin Usage API & UI:** [security.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/security.py), [schemas/admin.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/admin.py), [api/v1/admin.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/admin.py), [router.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/router.py), [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts), [client.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/client.ts), and [Header.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/Header.tsx).
- **Tests & Roadmap:** [test_admin.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_admin.py) and [IMPROVEMENTS.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/docs/IMPROVEMENTS.md).

### 3. Applied Python & Frontend Patterns
- **Role-Gated Dependency Composition:** `require_admin_session` composes `get_current_session` via FastAPI `Depends` and enforces `role == "admin"` before touching Redis or PostgreSQL.
- **Zero Extra Traffic for Demo Users:** `Header.tsx` skips fetching `/api/v1/admin/usage` entirely when `role !== "admin"`, avoiding unnecessary `403` network requests on demo logins.

### 4. Verification Steps
```bash
cd frontend && npm run build
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
```

### 5. Agent's Critical Reflection & Trade-offs
- **Manual Refresh in Header Pill:** The admin pill loads on login/page mount and refreshes on click rather than polling on a background interval, keeping idle background requests at zero while remaining one click away.

### 6. Future Improvements
- **Frontend Test Harness (`IMP-09`):** Add Vitest unit specs for `pipelineConfig.ts`, `useArenaStream.ts` SSE parsing, and `StrategyForm`, plus Playwright E2E smoke tests.


---

## Milestone 8: Retrieval Near-Miss Inspector ("Cutoff Line"), Golden Eval Export & Langfuse Trace Enrichment

### 1. Architectural Decisions & Trade-offs
- **Zero-Cost Near-Miss Slicing:** `HybridRetrievalService.retrieve` keeps `candidate_k` and FlashRank `pool_size` bounded strictly by `top_k`, while slicing up to `top_k + near_miss_k` (`near_miss_k = 3`) from the already-scored FlashRank/RRF candidate pool (`chunks = ranked[:top_k]` and `near_miss_chunks = ranked[top_k : top_k + near_miss_k]`, with `max_context_tokens` overflow prepended to `near_miss_chunks`). Zero extra DB queries, embeddings, or FlashRank passes.
- **Backward-Compatible JSONB Schema:** Added `near_miss_chunks: list[RetrievedChunk] = Field(default_factory=list)` on both `RetrieveResponse` and `RetrievalSnapshot`, so legacy `ArenaRun` rows deserialize seamlessly without a DB migration.
- **Client-Side Golden Eval Exporter:** Built `ExportEvalModal.tsx` 100% client-side with zero extra LLM calls, outputting exact `tests/evals/golden_dataset.json` items (`{ id, filename, query, expected_output, expected_facts }`) with citation stripping, winner pre-selection, chunk-derived fact chips, and iframe-safe copy/download.
- **Langfuse Full-Run Trace Enrichment (Without Chunk Duplication):** Enriched `arena_run` root `input` (`query`, `mode`, `model_{a,b}`, `index_{a,b}_id`, `config_{a,b}`), `retrieval_*` span `output` (`telemetry`, `chunks`, `near_miss_chunks`) with independent per-side span lifetimes in dual-retrieval runs, and root `output` (`response_{a,b}`, `metrics_{a,b}`, `eval_result`), keeping `generation_*` `input_data` compact (`chunk_ids` only) and never logging `Document.raw_text` or embeddings. Added native UTC `completion_start_time` + `total` token usage on `generation_{a,b}`, upgraded `llm_judge` to a `GENERATION` observation with `judge_model`, `usage_details`, `cost_details`, and grounding references (`chunk_ids_{a,b}`, `rubric`), and configured OpenTelemetry `service.name` (`OTEL_SERVICE_NAME="chunk-me-api"`) on the Langfuse `TracerProvider`.

### 2. File Structure & Data Flow Walkthrough
- **Backend Retrieval, Observability & Arena:** [core/config.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/config.py), [observability/langfuse_client.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/observability/langfuse_client.py), [schemas/retrieval.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/retrieval.py), [schemas/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/arena.py), [services/retrieval.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/retrieval.py), [services/evaluator.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/evaluator.py), and [services/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/arena.py).
- **Frontend Near-Miss & Eval Export:** [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts), [useArenaStream.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/useArenaStream.ts), [ChunksInspector.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/ChunksInspector.tsx), [CopyButton.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/ui/CopyButton.tsx), [ExportEvalModal.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/ExportEvalModal.tsx), [ArenaRunCard.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/ArenaRunCard.tsx), and [CenterArenaPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/CenterArenaPane.tsx).
- **Tests & Docs:** [test_reranker.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_reranker.py), [test_arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_arena.py), and [PLAN.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/docs/PLAN.md).

### 3. Applied Python & Frontend Patterns
- **Context-Budget Spillover Into Near-Misses:** When `max_context_tokens` truncates `final_chunks`, dropped passages are preserved at the front of `near_miss_chunks` so users see *why* a candidate was excluded from the prompt.
- **Shared Iframe-Safe Clipboard Helper:** Reused `copyText()` from `CopyButton.tsx` inside `ExportEvalModal.tsx` (`navigator.clipboard.writeText` with hidden `<textarea>` + `execCommand("copy")` fallback).

### 4. Verification Steps
```bash
cd frontend && npm run build
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
```

### 5. Agent's Critical Reflection & Trade-offs
- **Client-Side Heuristic Fact Suggestions:** `ExportEvalModal.tsx` derives `expected_facts` suggestion chips from section headers and first sentences of cited chunks rather than calling an LLM, keeping exports instantaneous and `$0` at the cost of occasional manual fact refinement.

### 6. Future Improvements
- **Milestone 12 (Chunk Highlighting in `ChunksInspector`):** Add inline matched-child spans, citation-grounding sentence highlights, and query keyword highlights across both `top_k` and `near_miss_chunks`.


---

## Milestone 13: Profiler Agent Audit, Calibration & Risk-Aware HITL Hardening

### 1. Architectural Decisions & Trade-offs
- **Stratified 5-Zone Sampling & Multi-Signal Unfenced Code Detector:** Replaced the coarse 3-slice excerpt sampler with 5 stratified bands (`10%`, `30%`, `50%`, `70%`, `90%`) plus the densest detected `code_hotspot` / `table_hotspot` slice (`sample_zones` paired with `sample_excerpts`), so late-chapter code listings (`sh1106.py`, `neopixel_ring.py`) are always visible without duplicating `raw_text` in JSONB. Added a multi-signal contiguous-run detector (`>= 2` consecutive lines matching strong Python/C/PIO syntax or 4+ space indented code punctuation) while explicitly ignoring Markdown lists, blockquotes, and tables.
- **Transparent Strategy Guardrails + 1-Click Alternative (`alternative_config`):** Fixed `_ProfilerLLMOutput` and `_llm_output_to_recommendation()` to forward `SemanticConfig.max_chunk_size` (via Gemini-JSON-Schema-safe non-nullable `semantic_max_chunk_size`), `ParentChildConfig.parent_overlap`, and `contextual_prefix` across all four chunking variants. Rather than silently overriding the LLM's strategy choice, `calibrate_recommendation()` keeps the chosen strategy transparent, caps `SemanticConfig.max_chunk_size` (`800–1024` tokens) when code blocks, dense tables, or `>= 3000` tokens are detected, populates `alternative_config` (`Parent-Child` or `Recursive` with `contextual_prefix=True`), and emits quota/latency warnings (suggesting OpenRouter embeddings if Gemini free-tier HTTP 429 occurs).
- **Deterministic Confidence Calibration & Langfuse Cost Accuracy:** Enforced rubric-based ceilings (`High`: `0.80–0.88`, `Medium`: `0.65–0.79`, `Low`: `0.45–0.64`) backed by `calibration_factors` in both heuristic and LLM paths, and updated `profiler_llm` Langfuse generation spans to record resolved `model=result.model`, total token counts, and `cost_details`.
- **Zero-Migration Compatibility:** All new fields on `DocumentFeatures` and `ProfilerRecommendation` carry backward-compatible defaults so existing PostgreSQL JSONB rows and LangGraph checkpoints deserialize cleanly.

### 2. File Structure & Data Flow Walkthrough
- **Schemas:** [profiler.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/profiler.py) (`ConfidenceTier`, technical variance fields, `calibration_factors`, `risk_warnings`, `alternative_config`).
- **Analyzer & Agent:** [analyzer.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/analyzer.py) (`_is_unfenced_code_line`, `_extract_stratified_samples`, `calibrate_recommendation`, rebalanced `recommend_heuristic`) and [profiler.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/agents/profiler.py) (`_PROFILER_SYSTEM_PROMPT`, `_ProfilerLLMOutput`, `_llm_output_to_recommendation`, `profiler_llm` span telemetry).
- **Frontend HITL UI:** [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts), [ProfilerCard.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/ProfilerCard.tsx) (color-coded `Tier (%)` badge, tooltip breakdown, 3x2 tooltip enrichment, `Risk & Trade-offs` box), and [LeftPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/LeftPane.tsx) (1-click `"Switch to <Alt Strategy>"` toggle in Human-in-the-Loop Approval).
- **Tests & Docs:** [test_analyzer.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_analyzer.py), [test_profiler_agent.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_profiler_agent.py), and [PLAN.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/docs/PLAN.md).

### 3. Applied Python & Frontend Patterns
- **Single Shared Post-Processing Calibrator:** Extracted `calibrate_recommendation()` so both heuristic fallback and LLM structured output pass through identical parameter caps, confidence ceilings, factor attribution, and risk warning generation without duplicate logic.
- **Gemini-Safe Flat Structured Output:** Used non-nullable `int` (`semantic_max_chunk_size: int = 1024`, `0` = uncapped) and `bool` fields on `_ProfilerLLMOutput` to stay 100% compatible with `google-genai` JSON Schema mode.

### 4. Verification Steps
```bash
cd frontend && npm run build
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
```
- **Manual Arena Benchmark (`RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf`):** Upload the 54-page MicroPython SDK PDF, approve Side B using the calibrated recommendation (e.g., `Parent-Child` with `parent_overlap=120, contextual_prefix=True`), add Side A (`Semantic Breakpoints`, `breakpoint=0.8`, `min_size=100`, `max_size=No cap`), and compare across `neopixel_ring.py` / `sh1106.py` code listings, pinout/register tables, and callouts in **Strategy A vs B** mode.

### 5. Agent's Critical Reflection & Trade-offs
- **Regex Heuristic vs. AST Parsing:** Multi-signal line classification avoids pulling language parsers/tree-sitter into the `$0/mo` Docker image and requires `>= 2` contiguous code lines to minimize false positives on prose, though exotic DSL snippets lacking standard syntax markers may still count as prose.

### 6. Future Improvements
- **Interactive Chunk Length Histogram in `ProfilerCard`:** Surface min/median/p95 chunk token distribution previews after indexing so users can visually compare capped vs. uncapped strategy variance before entering the Arena.


---

## Milestone 11: Synthetic Test Query Generator & Batch Evaluation Suite Runner

### 1. Architectural Decisions & Trade-offs
- **On-Demand Stratified Question Generator (`POST /api/v1/documents/{document_id}/suggest-questions`):** Implemented strict on-demand generation (never auto-triggered on upload or document switch) using a token-bounded 5-zone + hotspot sampler (`build_stratified_document_sample`, capped at 5,500 chars) and structured LLM output across 5 categories (`fact_lookup`, `multi_chunk_synthesis`, `tail_retrieval`, `comparison`, `abstention_probe`). Cached in Redis under `(document_id, sha256)` for 24h (`force_refresh` supported) with automatic Gemini -> OpenRouter fallback so suggestions remain available regardless of configured provider keys.
- **Client-Orchestrated Sequential Batch Runner (`useArenaStream` + `BatchRunnerPanel`):** Orchestrated 1–10 sequential queries directly over `POST /api/v1/arena/stream` with configurable `0s / 3s / 6s` inter-query pacing and `Pause / Resume / Skip / Stop` controls. Avoids new database tables and reverse-proxy SSE timeouts while preserving per-side error isolation and standard persisted `ArenaRun` cards. Global HTTP 429, budget-cap, and network/SSE errors auto-pause the batch cleanly on the failing query so users can wait and resume without wasting remaining queries.
- **Optional `run_eval` Toggle (`ArenaStreamRequest.run_eval`):** Added `run_eval: bool = True` across `ArenaStreamRequest`, `ArenaService`, `PipelineConfigDrawer`, and `BatchRunnerPanel` so latency-only benchmarks can skip `_evaluate_and_score` and the `llm_judge` Langfuse span completely to halve API RPM/cost.
- **Session-Pinned `BatchScorecard` & Smart `.json` Import:** Accepts both `golden_dataset.json` arrays and single `ExportEvalModal` exports, auto-filters to the active document's `filename` when matches exist, computes zero-cost client-side `Expected Facts` hit-rate % when `expected_facts` are attached, allows row-click telemetry inspection, and exports Markdown / JSON benchmark reports.

### 2. File Structure & Data Flow Walkthrough
- **Backend Schemas, Services & Routes:** [schemas/query_generator.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/query_generator.py), [schemas/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/arena.py), [services/query_generator.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/query_generator.py), [services/arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/arena.py), [api/v1/documents.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/documents.py), and [main.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/main.py).
- **Frontend UI & Streaming Orchestration:** [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts), [client.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/client.ts), [useArenaStream.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/useArenaStream.ts), [ArenaControls.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/ArenaControls.tsx), [PipelineConfigDrawer.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/PipelineConfigDrawer.tsx), [BatchRunnerPanel.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/BatchRunnerPanel.tsx), [BatchScorecard.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/BatchScorecard.tsx), and [CenterArenaPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/CenterArenaPane.tsx).
- **Tests & Docs:** [test_query_generator.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_query_generator.py), [test_arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_arena.py), and [PLAN.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/docs/PLAN.md).

### 3. Applied Python & Frontend Patterns
- **Typed `ArenaStreamOutcome` Return Union:** Replaced void SSE invocation with a discriminated outcome (`completed | aborted | error` with HTTP status and global-SSE error distinction) so batch orchestration reacts deterministically to rate-limit/budget errors vs. per-side model errors.
- **Shared `buildArenaRequest` Builder & Pipeline Cache Compatibility:** Reused one payload builder between single-turn `submitQuery` and `executeBatchLoop`, and wrote Redis entries using pipeline `.set(..., ex=...)` so both `redis.asyncio.Redis` and offline `FakeRedis` behave identically.

### 4. Verification Steps
```bash
cd frontend && npm run build
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
```

### 5. Agent's Critical Reflection & Trade-offs
- **Client-Side Pinned Scorecard Lifecycle:** Keeping `BatchScorecard` in session React state prevents stale `localStorage` desynchronization if individual runs are deleted, at the trade-off that refreshing the browser clears the aggregated table while leaving every individual `ArenaRun` persisted in PostgreSQL.

### 6. Future Improvements
- **Auto-Populate Suggested `expected_facts`:** Optionally emit 1–2 concise anchor facts per generated answerable suggestion in `QueryGeneratorService` so `BatchScorecard` displays `Expected Facts` hit-rates even on AI-generated batches without importing a JSON file.



---

## Issue #1: Baseline-First Configurability & Hidden Pipeline Magic Cleanup

### 1. Architectural Decisions & Trade-offs
- **Opt-In Chunking Controls with Backward-Compatible `config_hash`:** Added `repeat_section_header: bool = False` and `chunk_overlap: int | None = None` to `MarkdownConfig`, and `probe_window_threshold: int | None = None`, `probe_window_tokens: int | None = None`, and `chunk_overlap: int | None = None` to `SemanticConfig`. Both `MarkdownHeaderChunker` and `SemanticChunker` distinguish `chunk_overlap=0` (disable overlap) from `chunk_overlap=None` (auto heuristic) and gate continuation `[section_path]` prefixes and probe-window grouping explicitly. Default values are omitted from `compute_config_hash()` so pre-existing default indexes keep identical SHA-256 digests.
- **Strict-Only FTS & Configurable Rerank Pool Sizing:** Added `"strict_only"` to `FtsMode` so `HybridRetrievalService` skips relaxed `OR` query rewriting when strict matching is desired. Replaced dead settings (`retrieval_default_top_k`, `retrieval_rrf_k`) with `retrieval_rerank_pool_multiplier` and `retrieval_min_rerank_pool` plus per-request `rerank_pool_size: int | None = None` (1–200). Surfaced `rerank_candidates`, `reranker_model`, `reranker_max_length`, and `rerank_timed_out` on `RetrievalTelemetry` and fixed `hydration_enabled` so it is `True` only when `hydrate_parents=True` and `strategy == "parent_child"`.
- **Arena Config Mirroring, Retry Parity & `top_k` Alignment:** Aligned `top_k` max bound to `25` across backend schemas and frontend UI, mirrored a single provided `config_a`/`config_b` to both sides in `model_comparison` and `strategy_comparison`, added `run_eval: bool | None = None` to `ArenaRetrySideRequest` (with stale `eval_result` cleanup when `run_eval=False`), and forwarded `config`, `temperature`, and `run_eval` from `useArenaStream.ts`.
- **Baseline-First UX & Full UI Parity:** Added 1-click **"Clean Baseline"** controls in the Profiler HITL card (`LeftPane.tsx`), `ArenaControls.tsx`, and `PipelineConfigDrawer.tsx` backed by `createCleanBaselineSideConfig()` (`use_reranker=false`, `hydrate_parents=false`, `include_chunk_metadata=false`, `fts_mode="strict_only"`), exposed `RecursiveConfig.separators` and `#####`/`######` Markdown headers + Advanced Options in `StrategyForm.tsx`, and surfaced missing customization pills and reranker telemetry in `LatencyBreakdown.tsx`.
- **Ship E2E Checkpoint Hardening:** Updated `.agents/skills/ship/` (`SKILL.md` and `references/e2e-smoke.md`) to resolve DB/Redis hosts from `get_settings()`, serve `frontend/dist` from a single FastAPI daemon on a free port (`8010..8099`) without colliding with existing `:8000`/`:5173` dev servers, run bounded `curl --max-time 5` pre-flight checks, and use bounded Playwright navigation (`waitUntil: "domcontentloaded"`, `timeout: 15000`) with graceful fallback.

### 2. File Structure & Data Flow Walkthrough
- **Specs & Plans:** Feature `spec.md` / `plan.md` for `issue-1-baseline-first-configurability` (archived in git history).
- **Backend Config, Schemas, Services & Routes:** [config.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/config.py), [.env.example](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/.env.example), [main.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/main.py), [chunking.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/chunking.py), [retrieval.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/retrieval.py), [arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/arena.py), [markdown.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/chunkers/markdown.py), [semantic.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/chunkers/semantic.py), [reranker.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/reranker.py), [retrieval.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/retrieval.py), [arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/arena.py), and [api/v1/retrieval.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/retrieval.py).
- **Frontend UI & Types:** [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts), [pipelineConfig.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/utils/pipelineConfig.ts), [StrategyForm.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/StrategyForm.tsx), [LeftPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/LeftPane.tsx), [IndexList.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/IndexList.tsx), [ArenaControls.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/ArenaControls.tsx), [ArenaRunCard.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/ArenaRunCard.tsx), [CenterArenaPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/CenterArenaPane.tsx), [PipelineConfigDrawer.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/PipelineConfigDrawer.tsx), [useArenaStream.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/useArenaStream.ts), and [LatencyBreakdown.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/LatencyBreakdown.tsx).
- **Tests & Ship Skill:** [test_config.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_config.py), [test_chunking_schemas.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_chunking_schemas.py), [test_chunkers.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_chunkers.py), [test_reranker.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_reranker.py), [test_hydration.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_hydration.py), [test_retrieval_api.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_retrieval_api.py), [test_arena.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_arena.py), [test_hybrid_retrieval.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/integration/test_hybrid_retrieval.py), [SKILL.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/.agents/skills/ship/SKILL.md), and [e2e-smoke.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/.agents/skills/ship/references/e2e-smoke.md).

### 3. Applied Python & Frontend Patterns
- **Canonical Hash Default-Omission:** `compute_config_hash()` omits newly introduced optional/boolean fields when at their baseline defaults (`repeat_section_header=False`, `chunk_overlap=None`, `probe_window_threshold=None`, `probe_window_tokens=None`), keeping legacy index hashes stable without database migrations.
- **Zero-Migration JSONB Backward Compatibility:** Defaulted all new fields on `RetrievalTelemetry` and `SidePipelineConfig` so historical `ArenaRun` JSONB snapshots validate cleanly under `extra="forbid"`.
- **Single-Source Clean Baseline Preset:** Centralized `createCleanBaselineSideConfig()` and customization pill formatting in `pipelineConfig.ts` to prevent drift between `ArenaControls.tsx` and `PipelineConfigDrawer.tsx`.

### 4. Verification Steps
```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Static Snapshot Compatibility vs. Historical Provenance:** Omitting default values from `compute_config_hash` preserves existing pgvector indexes without re-embedding, though pre-existing Markdown/Semantic indexes created before this change keep their legacy chunk boundaries until explicitly rebuilt with new parameters.

### 6. Future Improvements
- **Per-Run Provenance Diff Highlighting:** Highlight parameter differences directly inside `ArenaRunCard` headers when comparing legacy runs against newly benchmarked Clean Baseline runs.



---

## Milestone 16: Configurable Reranker Selection & Table-Aware Reranking

### 1. Architectural Decisions & Trade-offs
- **Curated Allowlist & Foundational `core/model_catalog.py` Layering:** Extracted pure, zero-I/O catalog data (`ModelSpec`, `MODEL_CATALOG`, `get_model_spec`, `calculate_cost_usd`, `FlashRankModel`, `RerankerModel`, `CURATED_FLASHRANK_MODELS`, `CURATED_RERANKER_MODELS`) into `src/chunk_me/core/model_catalog.py` (with re-exports in `services/llm/base.py`, `services/llm/catalog.py`, `schemas/retrieval.py`, and `services/reranker.py`). This keeps `Settings` validation fail-fast for both `flashrank_model_name` and `llm_reranker_model` while maintaining strict top-down dependency direction without upward `core/` -> `services/` imports. Heavy ~4 GB GGUF models (e.g., `rank_zephyr_7b_v1_full`) are explicitly excluded to protect `$0/mo` container RAM and disk limits.
- **Thread-Safe Lazy LRU `RerankerRegistry`:** Built `RerankerRegistry` over an `OrderedDict[str, FlashRankReranker]` guarded by `threading.Lock` and capped at `flashrank_max_loaded_models=2` (`1..5`). FastAPI lifespan pre-warms strictly `default_model` (`ms-marco-MiniLM-L-12-v2`) and avoids holding external strong references (`app.state.reranker = None`, `HybridRetrievalService(reranker=None, reranker_registry=...)`) so evicted ONNX sessions are cleanly garbage-collected.
- **Table-Aware `LLMListwiseReranker` (`llm_listwise`):** Implemented an optional structured-output listwise reranker (`ListwiseRerankResponse(ranked_ids)`) using `LLMProvider.generate_structured(...)` (default `gemini-3.5-flash-lite`) with `1500`-token candidate truncation (`cl100k_base`) instead of MiniLM's 512-token prose-biased cutoff. Protected against prompt injection via `<untrusted_context>` / `<passage>` boundary framing and closing-tag escaping, bounded concurrency with `asyncio.Semaphore`, tracked spend via `DailyBudgetTracker` reserve/reconcile, instrumented Langfuse `generation` spans (attaching to Arena traces or opening standalone traces on `/retrieve`), and handled `asyncio.CancelledError` on timeout so budget settles to `0.0` and spans close with `level="ERROR"`.
- **Uniform Protocol & Baseline-First Configurability:** Kept `use_reranker=False` as Clean Baseline and `reranker_model=None` defaulting to `ms-marco-MiniLM-L-12-v2` with zero database migrations. Added `TraceableReranker` (`@runtime_checkable` protocol) and `RerankerError` (`LLMRerankerBudgetError(RerankerError)`) so `HybridRetrievalService` stays decoupled from concrete LLM/provider types and degrades cleanly to RRF order on timeout, resolution failure, or lazy ONNX/LLM errors. Included `reranker_model` in `SidePipelineConfig.retrieval_key()` so Arena `ablation` runs comparing two rerankers execute independent parallel `retrieval_a` and `retrieval_b` spans.

### 2. File Structure & Data Flow Walkthrough
- **Specs, Plans & Reference Docs:** Feature `spec.md` / `plan.md` for `m16-configurable-reranker` (archived in git history), [RAG_CONFIG_SPEC.md](RAG_CONFIG_SPEC.md), [.env.example](../.env.example).
- **Backend Core, Schemas, Services & Routes:** [model_catalog.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/model_catalog.py), [config.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/core/config.py), [base.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/llm/base.py), [catalog.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/llm/catalog.py), [retrieval.py (schemas)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/retrieval.py), [arena.py (schemas)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/arena.py), [reranker.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/reranker.py), [retrieval.py (service)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/retrieval.py), [arena.py (service)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/arena.py), [retrieval.py (API)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/retrieval.py), and [main.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/main.py).
- **Frontend UI & Types:** [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts), [pipelineConfig.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/utils/pipelineConfig.ts), [PipelineConfigDrawer.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/PipelineConfigDrawer.tsx), [ArenaControls.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/ArenaControls.tsx), [CenterArenaPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/center-pane/CenterArenaPane.tsx), and [LatencyBreakdown.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/right-pane/LatencyBreakdown.tsx).
- **Unit Tests:** [test_reranker_registry.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_reranker_registry.py), [test_llm_reranker.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_llm_reranker.py), and [test_arena_reranker_ablation.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_arena_reranker_ablation.py).

### 3. Applied Python & Frontend Patterns
- **`@runtime_checkable` `TraceableReranker` Protocol Extension:** Keeps standard `Reranker` implementations (`FlashRankReranker` and test stubs) minimal while enabling Langfuse span propagation when `TraceableReranker` is present.
- **Deterministic Tail Append Scoring (`1.0 / (rank + 1)`):** `LLMListwiseReranker._score_ranked_ids` filters unknown/duplicate IDs from structured LLM output and deterministically appends omitted candidate IDs in incoming RRF order so candidate counts and `near_miss_chunks` stay invariant.
- **`asyncio.CancelledError` Budget & Span Settlement:** Catches `asyncio.CancelledError` explicitly alongside `Exception` inside `LLMListwiseReranker.rerank` so `asyncio.timeout` cancellation reconciles reserved spend back to `0.0` and closes Langfuse spans with `ERROR` status before re-raising.

### 4. Verification Steps
```bash
uv run pytest tests/unit/test_config.py tests/unit/test_reranker.py tests/unit/test_reranker_registry.py tests/unit/test_llm_reranker.py tests/unit/test_retrieval_api.py tests/unit/test_arena.py tests/unit/test_arena_reranker_ablation.py tests/unit/test_hydration.py tests/integration/test_hybrid_retrieval.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Single-Prompt Listwise Ranking vs. Sliding Window:** Sending `rerank_pool_size` passages (default `20`, max `1500` tokens each) in one structured call minimizes latency and avoids pairwise quadratic LLM calls, at the trade-off that very large `rerank_pool_size` values (`> 40` long parent passages) increase prompt size and output JSON list length.
- **Offline Verification vs. Live BLS PDF Benchmark:** Automated unit, Postgres/Redis integration, and Playwright E2E smoke checks are verified; live 8-query BLS Employment Situation A/B runs (`data-tests/test-15-12/source.pdf`) remain a manual Arena benchmark action when running against live Gemini/OpenRouter quotas.

### 6. Future Improvements
- **Per-Reranker Cost & Latency Breakdown in `SessionBenchmarks`:** Group Arena `ablation` leaderboard rows by `(strategy, reranker_model)` so `rank-T5-flan` vs `llm_listwise` vs `ms-marco-MiniLM-L-12-v2` relevancy and cost deltas aggregate automatically across batch suites.
- **Adaptive Sliding-Window Listwise Fallback:** Automatically chunk oversized `rerank_pool_size > 30` pools into overlapping listwise tournament windows when `rerank_target="parent"` is paired with large parent sizes.

---

## Milestone 14: Spatial PDF Cleanup & Structured Key-Value Table Indexing

### 1. Architectural Decisions & Trade-offs
- **Zero-Dependency Sliding-Window Spatial DBSCAN (`services/pdf_spatial.py`):** Implemented pure-NumPy 2D/3D normalized margin clustering (`[x0/W, y0/H, y1/H]`, `eps=0.045`, `min_distinct_pages=4`) over sliding 10-page windows (`stride=5`) instead of adding `scikit-learn`, keeping the `$0/mo` Docker image lean while adapting cleanly to chapter-header transitions across long datasheets. Candidate blocks are restricted to top/bottom `12%` margin bands with safety guards against long body paragraphs (`> 160` chars), tall sidebars (`> 40%` page height), numbered headings, and multi-column/table rows, plus digit-masked normalized text repetition checks (`min(min_distinct_pages, 3)` for unguarded blocks, `min_distinct_pages` for guarded blocks) so unique body text at standard 1-inch margins is never mass-redacted.
- **Dual Raw/Cleaned Document Persistence & Baseline-First Hashing:** Added nullable `cleaned_raw_text` (`TEXT`) and `cleaned_page_map` (`JSONB`) on `documents` via Alembic migration `0003_cleaned_document_text`, while keeping non-PDFs and header-free PDFs at `None`. All three M14 flags (`strip_headers_footers=False`, `normalize_dot_leaders=False`, `table_format="markdown"`) live on `_BaseChunkingConfig` across all 4 strategy variants and are omitted from `compute_config_hash()` when at their baseline defaults so pre-M14 index hashes remain unchanged. `IndexingService.get_or_create_index()` normalizes `strip_headers_footers=True` back to `False` when `Document.cleaned_raw_text is None` so non-UI API callers cannot create misleading `+clean` indexes on raw text.
- **Acyclic Preprocessing vs. Chunking Layering (`table_compressor.py` -> `chunkers/kv_tables.py`):** Separated pre-chunking dot-leader normalization, pipe-table stitching, caption/section resolution, and KV serialization (`table_compressor.py`) from token-bounded row splitting and multi-strategy chunk orchestration (`services/chunkers/kv_tables.py`). Introduced a narrow `@runtime_checkable` `ContextAwareChunker` protocol in `services/chunkers/base.py` implemented by `MarkdownHeaderChunker.chunk_with_context()` so prose chunks following compressed KV tables preserve their active ATX `section_path` hierarchy without duplicating header-stack state machines or creating package import cycles.
- **Index-Time Dot-Leader & Key-Value Table Compression:** When `normalize_dot_leaders=True`, dot/spaced-dot runs (`(?:\.[ \t]*){4,}`) collapse into `" | "` outside ```` ``` ```` / `~~~` fences (and into single spaces inside existing Markdown pipe-table cells so column counts remain intact for downstream table parsing), preserving ellipses (`...`), decimals, version strings, and exact `PageSpan` offsets. When `table_format="key_value"`, cross-page pipe tables split strictly across `PageSpan` boundaries are stitched (stripping duplicated header/separator rows), serialized as `Table: <caption_or_section>\n- Col: Val`, split strictly on row boundaries across all 4 strategies (`Recursive`, `Parent-Child`, `Semantic`, `Markdown`), and retain `raw_table_markdown` inside `chunks.metadata_json`.

### 2. File Structure & Data Flow Walkthrough
- **Specs & Plans:** Feature `spec.md` / `plan.md` and `milestone-14-spatial-pdf-tables.md` blueprint (archived in git history).
- **Database & Migrations:** [0003_cleaned_document_text.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/alembic/versions/0003_cleaned_document_text.py), [models.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/db/models.py).
- **Schemas, Services, Agents & API:** [documents.py (schemas)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/documents.py), [chunking.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/chunking.py), [profiler.py (schemas)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/schemas/profiler.py), [pdf_spatial.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/pdf_spatial.py), [parser.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/parser.py), [table_compressor.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/table_compressor.py), [base.py (chunkers)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/chunkers/base.py), [markdown.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/chunkers/markdown.py), [kv_tables.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/chunkers/kv_tables.py), [__init__.py (chunkers)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/chunkers/__init__.py), [indexing.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/indexing.py), [analyzer.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/services/analyzer.py), [profiler.py (agent)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/agents/profiler.py), and [documents.py (API)](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/src/chunk_me/api/v1/documents.py).
- **Frontend UI & Types:** [types.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/api/types.ts), [pipelineConfig.ts](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/utils/pipelineConfig.ts), [LeftPane.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/LeftPane.tsx), [ProfilerCard.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/ProfilerCard.tsx), [StrategyForm.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/StrategyForm.tsx), and [IndexList.tsx](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/frontend/src/components/left-pane/IndexList.tsx).
- **Tests:** [test_pdf_spatial.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_pdf_spatial.py), [test_table_compressor.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_table_compressor.py), [test_chunking_schemas.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_chunking_schemas.py), [test_analyzer.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_analyzer.py), [test_profiler_agent.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_profiler_agent.py), [test_parser.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_parser.py), [test_documents_api.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/unit/test_documents_api.py), and [test_indexing_db.py](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/tests/integration/test_indexing_db.py).

### 3. Applied Python & AI Engineering Patterns
- **Shared `_BaseChunkingConfig` Mixin:** Centralizes `ConfigDict(extra="forbid")` and the 5 cross-cutting ingestion fields across `RecursiveConfig`, `ParentChildConfig`, `SemanticConfig`, and `MarkdownConfig` without altering the Pydantic v2 discriminated union contract.
- **`@runtime_checkable` `ContextAwareChunker` Protocol:** Allows `chunk_with_kv_tables()` to preserve cross-slice hierarchical section context for `MarkdownHeaderChunker` via structural typing while keeping `Recursive`, `ParentChild`, and `Semantic` chunkers untouched.
- **Deterministic Guardrails & Hallucination Clamping:** `_apply_m14_calibration()` enables `strip_headers_footers`, `normalize_dot_leaders`, and `table_format="key_value"` when structural thresholds fire and explicitly clamps LLM-hallucinated `strip_headers_footers=True` back to `False` when `header_footer_blocks_stripped == 0`.
- **Graceful Off-Thread Degradation:** `_parse_pdf_sync()` runs spatial DBSCAN and PyMuPDF redaction inside `asyncio.to_thread()` bounded by `parse_timeout_seconds`, degrading cleanly to `cleaned_raw_text=None` on unexpected redaction errors without failing uploads.

### 4. Verification Steps
```bash
uv run alembic upgrade head
uv run python -c "import chunk_me.services.table_compressor; import chunk_me.services.chunkers; print('OK')"
uv run pytest tests/unit/test_pdf_spatial.py tests/unit/test_table_compressor.py tests/unit/test_chunking_schemas.py tests/unit/test_chunkers.py tests/unit/test_analyzer.py tests/unit/test_profiler_agent.py tests/unit/test_parser.py tests/unit/test_documents_api.py tests/integration/test_indexing_db.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **In-Memory Double PDF Open for Redaction:** `_parse_pdf_sync()` re-opens the PDF byte stream inside `extract_spatial_cleaned_pdf()` rather than sharing the raw `pymupdf.Document` handle, trading a small parse-time CPU overhead on PDFs with `>= 4` pages for complete isolation if optional redaction fails.
- **Offline Tests vs. Live Datasheet Benchmarks:** All automated unit tests, Neon PostgreSQL integration tests, and Playwright E2E smoke checks pass (`216 passed, 1 skipped` eval suite); head-to-head Arena `Strategy A vs B` / Batch Runner recall benchmarks on the Raspberry Pi Pico datasheet and BLS Employment Situation PDF remain a live-quota manual benchmark run.

### 6. Future Improvements
- **Single-Handle PDF Parse & Spatial Pass:** Share a single opened `pymupdf.Document` handle inside `_parse_pdf_sync()` (copying or redacting only after raw Markdown extraction) to halve PDF decode overhead on large multi-hundred-page manuals.
- **In-Place Re-Parse Endpoint for Pre-M14 PDFs:** Expose an optional admin/session re-parse endpoint to backfill `cleaned_raw_text` on historical PDFs uploaded prior to migration `0003` without requiring re-upload.

---

## Milestone 18: Persisted Benchmark Reports, `/api/v1/results` API & `/results/{id}` Analytics UI

### 1. Architectural Decisions & Trade-offs
- **TTL-Independent Self-Contained JSONB Snapshots (`benchmark_reports`):** Stored persisted benchmark payloads (`payload_json`), summary metadata (`experiment_meta`), and Markdown conclusions (`conclusions_md`) in a dedicated `benchmark_reports` table with **no** `ON DELETE CASCADE` foreign keys to `documents` or `arena_runs`. When `SessionCleanupWorker` purges expired temporary guest uploads after 24 hours, saved reports remain intact and self-contained (preserving retrieved chunks, near-miss cutoff chunks, telemetry, judge scores, and Langfuse trace URLs).
- **Optional Bearer Auth & Existence-Leakage Prevention:** Added `get_optional_session` (`src/chunk_me/core/security.py`) and `apiFetchOptionalAuth` (`frontend/src/api/client.ts`) so `/results` and `/results/{id_or_slug}` work anonymously for `is_public=True` reports while seamlessly granting access to session-owned private reports (and recovering cleanly by clearing stale expired JWTs from `sessionStorage` and retrying anonymously). Private reports accessed by non-owners return `HTTP 404` rather than `403` to prevent existence leakage; only `admin` sessions may publish `is_public=True` (`demo` sessions receive `HTTP 403`).
- **Server-Enforced Summary Stats & Deterministic 5-Bucket Failure Taxonomy:** Implemented `classify_side_failure` / `compute_failure_taxonomy` across 5 mutually prioritized root-cause buckets (`reranker_demotion`, `cutoff_miss`, `retrieval_or_chunking_miss`, `synthesis_or_citation_error`, `abstention_error`) and mirrored it in `parseResultsJson.ts`, keeping Answerable Quality separate from Abstention Pass Rate. `_enrich_experiment_meta` overwrites any caller-supplied `run_count`, `total_cost_usd`, or `failure_taxonomy` keys, and `_extract_summary_stats` guards against boolean/negative values before falling back to payload recomputation.
- **Native Schema (`schema_version: 1`) + Legacy Compatibility & XSS Hardening:** Extended `parseResultsJson.ts` to detect native `BenchmarkReportPayload` (`schema_version: 1`) while preserving backward compatibility for legacy Langfuse Arena export arrays (`/data/results.json`) and Batch Scorecard JSON drops. Validated `langfuse_trace_url` (`http://`/`https://` only) in `BenchmarkReportRunEntry` and added `sanitizeExternalHttpUrl` in `safeMarkdown.tsx` alongside existing `skipHtml` / image-beacon protections.
- **Modular Frontend Decomposition & Baseline-First Configurability:** Persisting reports is strictly opt-in via `POST /api/v1/results` or the Batch Runner **Save / Publish Report** modal (`SaveBenchmarkReportModal.tsx`), leaving baseline ingestion, retrieval, and Arena workflows untouched. Extracted `SavedReportsDirectory.tsx`, `ReportConclusionsCard.tsx`, and `TrialInspectorTable.tsx` from `ResultsReportPage.tsx` to keep components focused and maintainable.

### 2. File Structure & Data Flow Walkthrough
- **Specs & Plans:** [spec.md](features/m18-benchmark-reports/spec.md), [plan.md](features/m18-benchmark-reports/plan.md), [milestone-18-benchmark-reports.md](plan/milestone-18-benchmark-reports.md).
- **Database & Migration:** [0004_benchmark_reports.py](../alembic/versions/0004_benchmark_reports.py), [models.py](../src/chunk_me/db/models.py), [db/\_\_init\_\_.py](../src/chunk_me/db/__init__.py).
- **Backend Core, Schemas, Services, Routes & SEO:** [security.py](../src/chunk_me/core/security.py), [results.py (schemas)](../src/chunk_me/schemas/results.py), [schemas/\_\_init\_\_.py](../src/chunk_me/schemas/__init__.py), [results.py (service)](../src/chunk_me/services/results.py), [results.py (API)](../src/chunk_me/api/v1/results.py), [router.py](../src/chunk_me/api/v1/router.py), and [main.py](../src/chunk_me/main.py) (path-scoped `_check_post_body_limit` + route-aware canonical SEO tags for `/results/{id_or_slug}` omitting `/data/results.json` preload).
- **Frontend API, Parser, Charts & UI:** [types.ts](../frontend/src/api/types.ts), [client.ts](../frontend/src/api/client.ts), [safeMarkdown.tsx](../frontend/src/utils/safeMarkdown.tsx), [App.tsx](../frontend/src/App.tsx), [parseResultsJson.ts](../frontend/src/components/results/parseResultsJson.ts), [ResultsCharts.tsx](../frontend/src/components/results/ResultsCharts.tsx) (`StageLatencyChart`, `QualityCostParetoChart`, `FailureTaxonomyChart`), [ResultsReportPage.tsx](../frontend/src/components/results/ResultsReportPage.tsx), [SavedReportsDirectory.tsx](../frontend/src/components/results/SavedReportsDirectory.tsx), [ReportConclusionsCard.tsx](../frontend/src/components/results/ReportConclusionsCard.tsx), [TrialInspectorTable.tsx](../frontend/src/components/results/TrialInspectorTable.tsx), [WorkbenchShell.tsx](../frontend/src/components/WorkbenchShell.tsx), [BatchRunnerPanel.tsx](../frontend/src/components/center-pane/BatchRunnerPanel.tsx), [BatchScorecard.tsx](../frontend/src/components/center-pane/BatchScorecard.tsx), [CenterArenaPane.tsx](../frontend/src/components/center-pane/CenterArenaPane.tsx), and [SaveBenchmarkReportModal.tsx](../frontend/src/components/center-pane/SaveBenchmarkReportModal.tsx).
- **Tests:** [test_results_api.py](../tests/unit/test_results_api.py) and [test_results_db.py](../tests/integration/test_results_db.py).

### 3. Applied Python & AI Engineering Patterns
- **Dual-Source Snapshot Builder (`arena_run_ids` vs Bounded Direct Payload):** `BenchmarkReportCreate` enforces mutually exclusive `arena_run_ids` or `payload` with strict 10 MiB payload / 1 MiB metadata byte guards mirrored in `_check_post_body_limit` middleware.
- **Slug Normalization & Collision Suffixing:** `slugify_title` ASCII-folds titles, enforces `^[a-z0-9][a-z0-9-]{2,79}$`, avoids reserved route words (`new`, `data`, `api`, `assets`, `edit`, `compare`), and `resolve_unique_slug` retries `-2..99` (plus `IntegrityError` handling) on collisions.
- **Deterministic Root-Cause Attribution:** Ground-truth-aware (`expected_pages`, `expected_facts`) and heuristic fallback classifiers isolate retrieval/reranking failures (`reranker_demotion`, `cutoff_miss`, `retrieval_or_chunking_miss`) from generation/prompting failures (`synthesis_or_citation_error`, `abstention_error`).

### 4. Verification Steps
```bash
uv run alembic upgrade head
uv run pytest tests/unit/test_results_api.py tests/unit/test_static_serving.py tests/unit/test_auth.py tests/integration/test_results_db.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Client/Server Failure Classifier Duplication:** `classifySideFailureClient` in `parseResultsJson.ts` mirrors `classify_side_failure` in `src/chunk_me/services/results.py` so dropped local JSON files still populate `FailureTaxonomyChart` and per-row badges without a backend round-trip. Any future change to bucket thresholds must update both modules in lockstep.
- **Unbound List Endpoint & Synchronous `tsconfig.tsbuildinfo`:** `GET /api/v1/results` uses a bounded `limit` (`1..200`, default `50`) rather than cursor pagination for v1 simplicity. Two minor `LOW` frontend nits remain logged from review (`decodeURIComponent` guard on malformed `/results/%ZZ` paths in `App.tsx`, and request-sequence cancellation in `ResultsReportPage.tsx`).

### 6. Future Improvements
- **Cursor Pagination & Search on `/api/v1/results`:** Add cursor-based pagination and filename/title search filters as the saved report archive grows beyond 50–200 experiments.
- **Cross-Report Side-by-Side Diff View:** Allow comparing two persisted `/results/{slug}` snapshots across shared `questions.json` IDs (wired into Milestone 19's `rag_bench.py` experiment workflow).
- **Dynamic Server-Side OG Metadata for Public Slugs:** Lookup public `BenchmarkReport` title and summary stats inside `_render_seo_meta_block` so shared public `/results/{slug}` links render report-specific Open Graph descriptions.

---

## Milestone 19: CLI RAG Benchmark Runner & `rag-design` / `rag-run` Experiment Skills

### 1. Architectural Decisions & Trade-offs
- **Pure HTTP/SSE Runner With Zero New Dependencies (`src/chunk_me/bench/`, `scripts/rag_bench.py`):** Built the benchmark runner strictly over ChunkMe's existing HTTP/SSE API using `httpx`, `pydantic`, and `pydantic-settings` (no direct database or LLM imports, zero new runtime or dev dependencies). This keeps `rag_bench.py` runnable against local dev servers, staging containers, or Hugging Face Spaces deployments identically while honoring server-side auth, rate limits, and daily USD budget caps.
- **Shared + Per-Batch `configs.json` Inheritance & Baseline-First Enforcement (`schemas.py`):** `ExperimentConfig` resolves `shared.indexes`, `shared.pipeline_defaults`, and per-side `pipeline_overrides` into concrete `ResolvedBatchSpec` instances, inherits `index_a_key` when `side_b.index` is omitted in `model_comparison` or `ablation` modes, validates every batch offline against `ArenaStreamRequest` invariants using deterministic placeholder UUIDs, enforces explicit Baseline-First designation (`is_baseline=true`, `"baseline"` in label, or baseline index), and surfaces `baseline_warnings()` if a baseline index enables non-default ingestion flags (`contextual_prefix`, `strip_headers_footers`, `normalize_dot_leaders`, `table_format != "markdown"`).
- **M18 Single-Source-of-Truth Failure Attribution (`analysis.py`, `services/results.py`):** Rather than duplicating the 5-bucket failure taxonomy or abstention thresholds, promoted `is_abstention_entry` in `src/chunk_me/services/results.py` and delegated `classify_benchmark_side`, `_abstention_side_passed`, `compute_failure_taxonomy`, and `compute_report_total_cost` directly to `services/results.py`. CLI `analyze` reports and `/results/{slug}` UI analytics stay 100% consistent.
- **`pydantic-settings` Credentials, Atomic Checkpointing & `--max-usd` Guard (`client.py`):** `BenchEnvSettings` loads `ADMIN_PASSCODE` / `DEMO_PASSCODE` (and `ADMIN_ACCESS_PASSCODE` / `DEMO_ACCESS_PASSCODE`) without direct `os.environ` access and never prints tokens or passcodes. `atomic_write_model` / `atomic_write_text` write `.state.json` and `runs/<batch_id>/<question_id>.json` safely after each query, supporting `--max-usd` halting before launching the next query and scoped `--batch ... --no-resume` re-runs without wiping sibling batch checkpoints.
- **Paired Human-in-the-Loop Skills (`.agents/skills/rag-design/SKILL.md`, `.agents/skills/rag-run/SKILL.md`):** Separated experiment design (`goal.md`, hybrid `questions.json`, `configs.json`, optional `retrieve` probes, offline `validate` + `dry-run` stop gate) from execution (`run --max-usd`, `analyze`, failure-slice inspection, grounded `conclusions.md`, `publish` to `/results/{slug}`).

### 2. File Structure & Data Flow Walkthrough
- **Specs, Plans & Ignore Rules:** [spec.md](features/m19-cli-rag-bench/spec.md), [plan.md](features/m19-cli-rag-bench/plan.md), [milestone-19-cli-rag-bench.md](plan/milestone-19-cli-rag-bench.md), [.gitignore](../.gitignore) (ignoring `experiments/**/*.pdf`, `experiments/**/runs/`, and `experiments/**/.state.json`).
- **Benchmark Package (`src/chunk_me/bench/`):** [__init__.py](../src/chunk_me/bench/__init__.py), [schemas.py](../src/chunk_me/bench/schemas.py) (`ExperimentConfig`, `QuestionSet`, `RunState`, `DryRunEstimate`, `AnalysisSummary`, `build_retrieve_request`, `atomic_write_model`), [analysis.py](../src/chunk_me/bench/analysis.py) (`compute_percentile`, `compute_retrieval_ground_truth`, `analyze_experiment`, `build_report_payload`), [client.py](../src/chunk_me/bench/client.py) (`BenchEnvSettings`, `estimate_dry_run`, `merge_suggested_questions`, `RagBenchClient`).
- **Shared Results Helper & CLI:** [results.py](../src/chunk_me/services/results.py) (`is_abstention_entry`), [rag_bench.py](../scripts/rag_bench.py) (`validate`, `dry-run`, `suggest-questions`, `retrieve`, `run`, `analyze`, `publish`).
- **Project Skills:** [rag-design/SKILL.md](../.agents/skills/rag-design/SKILL.md), [rag-run/SKILL.md](../.agents/skills/rag-run/SKILL.md).
- **Tests:** [test_bench_schemas.py](../tests/unit/test_bench_schemas.py), [test_bench_analysis.py](../tests/unit/test_bench_analysis.py), [test_bench_client.py](../tests/unit/test_bench_client.py) (offline schema, 5-bucket classifier, `Recall@K`, `httpx.MockTransport` HTTP/SSE retry/budget/resume/publish, and CLI `main()` coverage).

### 3. Applied Python & AI Engineering Patterns
- **Dry-Run & Invariant Validation Without Spend:** Validates `configs.json` against `ArenaStreamRequest` and `SidePipelineConfig` schemas and computes per-batch USD/time bounds from `MODEL_CATALOG` before making any network call.
- **Resilient HTTP/SSE Execution:** `RagBenchClient` shares `_retry_delay_for_response` across `authenticate`, `_request_with_retry`, and `stream_arena_run` (`429 Retry-After` pacing, `5xx` + `TransportError` exponential backoff), decouples `401` token refresh from backoff attempts, resets `_SseRunAccumulator` per retry attempt, preserves caller headers across retries, and enforces read-only protection when `is_demo=True` documents lack a requested index.
- **Distilled Failure Slicing:** `analyze_experiment` collapses raw chunk payloads into compact `top_failure_slices` (rank, page, section, RRF/rerank scores, judge notes) capped at 25 slices so experiment analysis stays within agent context budgets.

### 4. Verification Steps
```bash
uv run pytest tests/unit/test_bench_schemas.py tests/unit/test_bench_analysis.py tests/unit/test_bench_client.py tests/unit/test_results_api.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
uv run python scripts/rag_bench.py --help
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Persisted Run Lookup Fallback vs. Premature Clean SSE EOF (Waived Round-3 Nit):** `_SseRunAccumulator.to_arena_run_read()` requires `run_id` and `retrieval_a` when `GET /api/v1/arena/runs` does not return the persisted run. As surfaced in Round 3 review, if a proxy closes an SSE stream cleanly (without `TransportError`) after `run_started` + `retrieval` but before `done`, and the persisted run lookup misses, `stream_arena_run()` could checkpoint a truncated fallback snapshot. Enforcing a `done_received` check in `_SseRunAccumulator.to_arena_run_read()` is a straightforward hardening follow-up.
- **Sequential Batch Query Execution:** `run_experiment` executes queries sequentially (with optional `--delay`) rather than fanning out concurrent Arena streams, trading wall-clock speed for predictable rate-limit pacing and exact `--max-usd` stopping.

### 6. Future Improvements
- **[Done — M26] Require `done` Frame in `_SseRunAccumulator`:** Reject premature clean SSE EOF before `event: done` so truncated proxy responses trigger a retry rather than being checkpointed.
- **Multi-Experiment Comparison Reports:** Extend `rag_bench.py` / `/results` to diff two `analysis_summary.json` snapshots across shared `question_id` sets.

---

## Feature: Custom Strategy Names & Document-Agnostic Config Presets CRUD

### 1. Architectural Decisions & Trade-offs
- **Custom Strategy Name Excluded from `config_hash` (`DocumentIndex.name`):** Added nullable `name VARCHAR(120)` to `document_indexes` outside `compute_config_hash()`. Identical chunking configurations still deduplicate without re-embedding, creating an existing config with a non-empty name updates the label in place (including on `IntegrityError` race recovery), and existing indexes can be renamed or cleared via `PATCH /api/v1/indexes/{index_id}` (`model_fields_set`-gated so `{}` is a no-op; `403` on read-only `is_demo=True` documents).
- **Atomic Profiler HITL `name` Persistence:** Passed optional `name` through `ProfilerAgent.approve_and_enqueue` using a backward-compatible `__chunkme_approve__` resume sentinel so `DocumentIndex.name` is stored before background indexing starts, avoiding an extra post-commit update in `approve_document_index`.
- **Document-Agnostic Config Presets (`config_presets`):** Stored presets purely as reusable JSONB config templates (`kind IN ('chunking', 'pipeline')`) with **zero** foreign-key coupling to `DocumentIndex`. Deleting or TTL-expiring a document never breaks presets, and any preset applies cleanly across any uploaded or demo document.
- **Session Isolation, Admin Public Presets & Cleanup:** Modeled preset visibility after `benchmark_reports`: private per session (`MAX_PRESETS_PER_SESSION = 50`, fail-closed session + IP write rate limits, expired by `purge_expired_private_presets`) plus admin-only `is_public=true` global presets. `_load_visible_preset` bypasses session scoping for admins (matching `services/results.py`), while `list_presets` stays scoped to `is_public | own` and skips any corrupted stored row instead of throwing `500`.
- **Discriminated Union Parity & Portaled UI:** Modeled `ConfigPresetCreate`/`ConfigPresetRead` as Pydantic v2 discriminated unions on `kind` (reusing `ChunkingConfigAdapter`) mirrored in `frontend/src/api/types.ts` and `PresetBarProps`. Portaled both the Save Preset modal and `ManagePresetsModal` to `document.body` via `createPortal` (preventing `LeftPane` transform clipping and `Header` stacking overlap), guarded `PipelineConfigDrawer`'s capture-phase `Escape` listener against open dialogs, and used `ConfirmModal` before destructive preset deletes.

### 2. File Structure & Data Flow Walkthrough
- **DB & Migration:** [models.py](../src/chunk_me/db/models.py) (`DocumentIndex.name`, `ConfigPreset`), [0005_names_and_presets.py](../alembic/versions/0005_names_and_presets.py) *(22-char revision ID fitting `alembic_version.version_num VARCHAR(32)`)*, [cleanup.py](../src/chunk_me/core/cleanup.py) (`purge_expired_private_presets`).
- **Backend Schemas, Services & Routes:** [documents.py](../src/chunk_me/schemas/documents.py) (`IndexJobStatus.name`, `UpdateIndexRequest`, shared `normalize_optional_strategy_name`), [profiler.py](../src/chunk_me/schemas/profiler.py) (`ApproveIndexRequest.name`, `CreateIndexRequest.name`), [presets.py](../src/chunk_me/schemas/presets.py), [indexing.py](../src/chunk_me/services/indexing.py) (`rename_index`, `IndexNotFoundError`, `DemoDocumentReadOnlyError`, `name` in `get_or_create_index`), [presets.py](../src/chunk_me/services/presets.py), [profiler.py](../src/chunk_me/agents/profiler.py), [documents.py](../src/chunk_me/api/v1/documents.py), [indexes.py](../src/chunk_me/api/v1/indexes.py), [presets.py](../src/chunk_me/api/v1/presets.py), [router.py](../src/chunk_me/api/v1/router.py).
- **Frontend API, Helpers & UI:** [types.ts](../frontend/src/api/types.ts), [client.ts](../frontend/src/api/client.ts), [format.ts](../frontend/src/utils/format.ts) (`formatStrategyType`, `getIndexDisplayName`), [PresetBar.tsx](../frontend/src/components/presets/PresetBar.tsx), [ManagePresetsModal.tsx](../frontend/src/components/presets/ManagePresetsModal.tsx), [StrategyForm.tsx](../frontend/src/components/left-pane/StrategyForm.tsx) (optional Strategy Name input, chunking PresetBar, embedding provider availability fallback), [IndexList.tsx](../frontend/src/components/left-pane/IndexList.tsx) (custom name display, strategy badge, inline rename), [LeftPane.tsx](../frontend/src/components/left-pane/LeftPane.tsx), [WorkbenchShell.tsx](../frontend/src/components/WorkbenchShell.tsx), [ArenaControls.tsx](../frontend/src/components/center-pane/ArenaControls.tsx), [PipelineConfigDrawer.tsx](../frontend/src/components/center-pane/PipelineConfigDrawer.tsx) (per-side pipeline PresetBar + Escape guard), [CenterArenaPane.tsx](../frontend/src/components/center-pane/CenterArenaPane.tsx), [ArenaRunCard.tsx](../frontend/src/components/center-pane/ArenaRunCard.tsx), [RightTelemetryPane.tsx](../frontend/src/components/right-pane/RightTelemetryPane.tsx), [LatencyBreakdown.tsx](../frontend/src/components/right-pane/LatencyBreakdown.tsx).
- **Tests:** [test_presets_api.py](../tests/unit/test_presets_api.py), [test_documents_api.py](../tests/unit/test_documents_api.py), [test_profiler_agent.py](../tests/unit/test_profiler_agent.py), [test_cleanup.py](../tests/unit/test_cleanup.py).

### 3. Applied Python / AI Engineering Patterns
- **Canonical Discriminated Unions & Partial PATCH Semantics:** `Field(discriminator="kind")` on backend preset DTOs and `model_fields_set` gating on `PATCH /api/v1/indexes/{id}` eliminate silent field-wiping and ambiguous union errors.
- **Router -> Service Layering:** `update_index` and `/api/v1/presets` delegate DB queries and authorization invariants to `services/indexing.py` and `services/presets.py`, mapping domain exceptions (`IndexNotFoundError`, `DemoDocumentReadOnlyError`, `PresetPermissionError`, `PresetLimitExceededError`) to HTTP statuses.
- **Portal Isolation & Nested Escape Handling:** `createPortal(..., document.body)` + `useId()` + capture-phase `[role="dialog"][aria-modal="true"]` checks + inline-edit-first `Escape` handling guarantee predictable modal UX inside transformed/layered panes.

### 4. Exact CLI Commands to Verify
```bash
uv run alembic upgrade head
uv run pytest tests/unit/test_documents_api.py tests/unit/test_presets_api.py tests/unit/test_profiler_agent.py tests/unit/test_cleanup.py tests/integration/test_indexing_db.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Soft Session Cap Check on `create_preset`:** `MAX_PRESETS_PER_SESSION = 50` uses `SELECT COUNT(*)` before `INSERT` without a transaction-scoped advisory lock, meaning concurrent bursts in the same session could briefly exceed 50 (bounded by the 30/min session+IP rate limit).
- **Pre-Existing `indexes.py` Sibling Routes:** `rename_index` was extracted into `services/indexing.py`, while pre-existing `get_index_status`, `delete_index`, and `retry_failed_index` still query directly inside the router to keep this PR tightly scoped.
- **Minor Logged Review Nits (`LOW`):** Reusing `normalize_optional_strategy_name` inside `services/indexing.py` for direct non-HTTP callers, guarding `setEditingIndexId` with `(prev) => (prev === indexId ? null : prev)` in `IndexList.tsx`, tightening `ManagePresetsModalProps` generically on `<T extends ConfigPreset>`, and moving `MAX_PRESETS_PER_SESSION` onto `Settings`.

### 6. Future Improvements
- **[Done — M24 / 0009_db_optimization_indexes] Index `config_presets.updated_at`:** Add a composite index on `(is_public DESC, updated_at DESC, id DESC)` in a follow-up migration if preset catalogs grow large.
- **Advisory Lock for Strict Cap Enforcement:** Wrap the count + insert inside `create_preset` with `pg_advisory_xact_lock` keyed on `session_id` if strict hard caps become necessary.
- **Container-Query Layout in `PipelineConfigDrawer`:** Switch `Reranker Model` / `Reranker LLM` grids in 3-pane `1440x900` Ablation mode to `@container` queries to prevent select label truncation.

---

## Milestone 20: Codebase Modular Refactoring

### 1. Architectural Decisions & Trade-offs
- **Strict 18-Target Scope With Zero Behavior Drift:** Decomposed all 18 blueprint-targeted oversized (`>600L`) modules across Phases 20A–20D into focused, acyclic modules `<= 600L` without changing HTTP/SSE contracts, PostgreSQL schemas, Alembic migrations, dependencies, or Baseline-First RAG invariants. Explicitly kept the 9 deferred files untouched (`table_compressor.py`, `api/types.ts`, `ReportConclusionsCard.tsx`, `bench/schemas.py`, `bench/client.py`, `test_results_api.py`, `test_documents_api.py`, `test_hydration.py`, `env_status.py`).
- **App-Root Placement Over Upward `core/` Imports (Review Round 1):** Initially moved `lifespan.py`, `middleware.py`, and `spa.py` into `core/`, which introduced upward imports from `core/` into `agents/`, `services/*`, and feature `schemas.results` constants. Relocated all three to `src/chunk_me/{lifespan,middleware,spa}.py` alongside `main.py` while keeping `core/sanitization.py` as a pure leaf helper (only `import re`).
- **Public `RetrievalDefaults` Contract Over Private `getattr` (Review Round 1):** Added a frozen `RetrievalDefaults` dataclass, `DEFAULT_RETRIEVAL_DEFAULTS`, and `HybridRetrievalService.retrieval_defaults()` so `services/arena/tracing.py` reads defaults without touching private `_candidate_multiplier`/`_min_candidates`/`_rerank_pool_multiplier`/`_min_rerank_pool` attributes.
- **Backward-Compatible Package Barrels & Lazy Entrypoints:** Converted `services/{evaluator,arena,retrieval,analyzer,results}.py` into packages with explicit sorted `__all__` lists (including private symbols imported by tests), kept `main.py` lazy (`__getattr__("app")` with `"app" not in vars(chunk_me.main)` and exact Starlette middleware LIFO order), and preserved all frontend value + `export type` barrel re-exports.
- **Acyclic Frontend Parser & Ref-Stabilized Hooks:** Broke the `formatParsers <-> aggregate` cycle by returning intermediate `{ runs, explicitSideA, explicitSideB }` payloads finalized in `aggregate.ts`. Preserved `draftText`/`lastParsedKeyRef` in `BatchRunnerPanel.tsx`, `drawerRef` on the outer `<div>` in `PipelineConfigDrawer.tsx`, single `useArenaStream()` ownership in `CenterArenaPane.tsx`, and added `requestSeqRef` stale-response guards and ref-pure `onSelectDocument` updates after review Rounds 1–2.

### 2. File Structure & Data Flow Walkthrough
- **Specs & Plans:** [spec.md](features/m20-modular-refactoring/spec.md), [plan.md](features/m20-modular-refactoring/plan.md), [milestone-20-modular-refactoring.md](plan/milestone-20-modular-refactoring.md).
- **Phase 20A — Frontend Results:** `parseResultsJson.ts` -> `parser/{types,failureTaxonomy,formatParsers,aggregate,csvExport}.ts`; `ResultsCharts.tsx` -> `charts/{chartHelpers,SuiteQualityChart,SuiteVerdictChart,SuiteLatencyChart,QuerySuiteHeatmap,StageLatencyChart,QualityCostParetoChart,FailureTaxonomyChart}.tsx`; `ResultsReportPage.tsx` -> `useResultsReportLoader.ts`, `ReportHeaderActions.tsx`, `ReportKpiStrip.tsx`.
- **Phase 20B — Backend Core, App Shell & Services:** `src/chunk_me/core/sanitization.py` (canonical `sanitize_fallback_reason`, updating `api/v1/documents.py` and `services/indexing.py`); `src/chunk_me/{main,lifespan,middleware,spa}.py`; `services/evaluator/{prompts,citations,evaluator,__init__}.py`; `services/arena/{prompts,tracing,repository,streaming,service,__init__}.py`; `services/retrieval/{sql,hydration,rerank_stage,service,__init__}.py`; `services/analyzer/{code_detection,scanner,calibration,analyzer,__init__}.py`; `services/results/{errors,taxonomy,builder,repository,__init__}.py`.
- **Phase 20C — Frontend Workbench Panes:** `CenterArenaPane.tsx` -> `useSuggestedQuestions.ts`, `useBatchExecution.ts`, `useArenaConfig.ts`, `useArenaHistory.ts`, `SuggestedQuestionsBar.tsx`, `ArenaHistoryList.tsx`; `PipelineConfigDrawer.tsx` -> `pipeline-config/{FormPrimitives,RetrievalSettingsSection,GenerationSettingsSection,PipelineSettingsPanel,ModeSetupSection}.tsx`; `StrategyForm.tsx` -> `strategy-form/{validation.ts,StrategySpecificFields.tsx,PreprocessingFields.tsx}`; `BatchRunnerPanel.tsx` -> `batch-runner/{batchImport.ts,BatchQueueEditor.tsx,BatchExecutionProgress.tsx}`; `LeftPane.tsx` -> `useLeftPaneDocuments.ts`, `HitlApprovalCard.tsx`.
- **Phase 20D — Unit Tests:** `tests/unit/{arena,bench,evaluator,reranker}_fixtures.py`, `test_openrouter_provider.py`, `test_langfuse_observability.py`, `test_evaluator_{citations,judge}.py`, `test_arena_{schemas,api,retry_side,streaming,eval_streaming,tracing_spans,tracing_config}.py`, `test_bench_{estimator,sse,runner,client}.py`, `test_llm_reranker.py`, `test_retrieval_rerank_integration.py`.

### 3. Applied Python / AI Engineering Patterns
- **Dataclass State Over `nonlocal` Closures:** `services/analyzer/scanner.py` encapsulates single-pass line-scanning counters and hotspot buffers in `_ScanState` + `ScanResult`, making `code_detection.py` symbols public and slimming `DocumentStructureAnalyzer.analyze()`.
- **Strict `mypy --strict` Explicit Re-Exports:** All 5 service package `__init__.py` files and `main.py` expose explicit sorted `__all__` lists (preserving `no_implicit_reexport = true` and `RUF022`). TypeScript barrels separate `export type` from value exports for `isolatedModules: true`.
- **Async Race Safety in React Hooks:** `useResultsReportLoader.ts` sequences async fetches/uploads/quick-publish via `requestSeqRef` and unmounts cleanly, while `useLeftPaneDocuments.ts` pairs functional `setDocuments` updaters with `selectedDocumentIdRef.current` so callbacks never run inside React state updaters.
- **Preserved Concurrency & Isolation:** `asyncio.TaskGroup` per-side SSE error isolation, `drain_sse_queue` cancellation, `asyncio.Semaphore` throttling, `BaseExceptionGroup` message unwrapping during retrieval failures, and contiguous `final_rank=len(results) + 1` in `rerank_stage.py`.

### 4. Exact CLI Commands to Verify
```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Waived Round 3 Narrow-Viewport Finding (`MEDIUM`):** Live Playwright at `390x844` on `/results/{slug}` caught a `+17px` horizontal overflow (`scrollWidth: 407`) when a report has a long unbroken underscore-delimited `document_filename` in `ReportHeaderActions.tsx:126-144`. Left intentionally unedited at the 3-round review cap and logged for a tiny follow-up (`break-words [overflow-wrap:anywhere]`).
- **`arena/service.py` At Exact `600L` Ceiling:** Adding `BaseExceptionGroup` unwrapping brought `src/chunk_me/services/arena/service.py` to exactly 600 lines; future changes there should extract trace setup or retry coordination into a sibling module rather than growing it past 600L.
- **Logged Non-Blocking Nits (`LOW`):** Guarding `handleConfirmDeleteReport` and `handleQuickPublishReport`'s `finally` in `useResultsReportLoader.ts`, `items-start sm:items-center` icon alignment and right-cluster `whitespace-nowrap` in `ReportHeaderActions.tsx`, importing `RetrievalDefaults` from the `chunk_me.services.retrieval` barrel in `arena/tracing.py`, making `_aggregate_parent_score` public in `hydration.py`, calling `trace.end()` on `asyncio.CancelledError` during retrieval in `arena/service.py`, and pre-existing mobile textarea/prop-count nits (`CenterArenaPane.tsx:419`, `BatchQueueEditor.tsx:45`, `ArenaHistoryListProps`, `ModeSetupSectionProps`).

### 6. Future Improvements
- **[Done — M26] Fix Mobile Filename Wrapping in `ReportHeaderActions.tsx`:** Add `break-words [overflow-wrap:anywhere]` to the header metadata `<p>` and `items-start sm:items-center` on the title/icon row so long underscore filenames never overflow at `390x844`.
- **Decompose Deferred >600L Modules When Touched:** Split `src/chunk_me/services/table_compressor.py` (759L), `frontend/src/api/types.ts` (645L), and `frontend/src/components/results/ReportConclusionsCard.tsx` (618L) in a focused follow-up PR if they continue growing.
- **Narrow `ArenaHistoryList` / `ModeSetupSection` Props:** Replace raw state setters and scroll refs on `ArenaHistoryListProps` with narrow intent callbacks when next extending Arena history.

---

## Milestone 15: PDF Figure Extraction & Cached Multimodal Vision Indexing

### 1. Architectural Decisions & Trade-offs
- **Two-Stage Offline Extraction + Lazy Cached Vision:** Extracted meaningful raster (`get_images`) and vector (`cluster_drawings`) figures offline during upload at `$0` LLM cost inside `asyncio.to_thread`, persisting compact JPEG thumbnails (`image/jpeg`, `<=600px`, `<=40 KB`, capped at `12` figures/document) in PostgreSQL `document_figures` (`ON DELETE CASCADE`). Used native PyMuPDF `Pixmap.tobytes("jpg", jpg_quality=...)` instead of WebP because PyMuPDF 2.2 lacks native WebP encoding, avoiding any new Pillow dependency.
- **Strict Baseline-First & Opt-In Configurability:** Added `include_figures: bool = False` across all 4 `ChunkingConfig` variants and omitted it from `compute_config_hash()` when `False` so every M1–M14 hash stays identical. Matching M14, `ProfilerAgent` and `calibrate_recommendation` may recommend `include_figures=True` with a Vision quota warning when diagrams are detected, while `HitlApprovalCard`'s **Clean Baseline** button keeps `include_figures: false`, `StrategyForm` defaults to `false` (disabled when `figureCount === 0`), and `IndexingService.get_or_create_index` clamps to `False` when a document has zero `DocumentFigure` rows.
- **Server-Configured Vision Providers With Safe Fallback:** Configured `vision_primary_model = "gemini-3.5-flash-lite"`, `vision_fallback_model = "openai/gpt-4.1-mini"`, `vision_concurrency = 2`, `vision_timeout_seconds = 25.0`, and `vision_cache_ttl_seconds = 604800` in `Settings` (validated via `get_model_spec`), registering providers in `lifespan.py` only when corresponding API keys are non-blank.
- **Bearer-Authenticated `blob:` Previews & CSP Update:** Served figure images via `GET /api/v1/documents/{document_id}/figures/{figure_id}/image` enforcing Bearer JWT + single-JOIN `load_accessible_figure()` (`is_demo=True OR session_id == current_session.session_id`) with `Cache-Control: private, max-age=3600`. Live Playwright review Round 1 caught `Content-Security-Policy: img-src 'self' data:;` blocking `URL.createObjectURL(blob)` previews; updated `src/chunk_me/middleware.py` to `img-src 'self' data: blob:;` and added `onError` degradation on both thumbnail and portal lightbox `<img>` elements.
- **Isolated Per-Figure Caption Persistence (Review Rounds 2–3):** Concurrent figure captioning in `IndexingService._build_figure_drafts` snapshots immutable `_FigureSnapshot` records, commits the read transaction before awaiting external Vision LLM calls (releasing pooled DB connections instead of sitting `idle in transaction`), persists each resolved caption via an isolated short-lived session (`UPDATE document_figures SET ... WHERE id = ...`) so transient DB commit failures never expire outer ORM state (`MissingGreenlet`), and cancels + awaits pending tasks cleanly in `finally:`.

### 2. File Structure & Data Flow Walkthrough
- **Specs & Plans:** [spec.md](features/m15-figure-vision-indexing/spec.md), [plan.md](features/m15-figure-vision-indexing/plan.md), [milestone-15-figure-vision-indexing.md](plan/milestone-15-figure-vision-indexing.md).
- **Database & Migration:** `src/chunk_me/db/models.py` (`DocumentFigure`, `Document.figures`, non-lazy `Document.figure_count` backed by `features["figure_count"]`), `src/chunk_me/db/figures.py` (`persist_document_figures`, `load_accessible_figure`), `alembic/versions/0007_document_figures.py`.
- **Extraction & Parsing:** `src/chunk_me/services/figure_extractor.py` (`_collect_page_rasters`, `_collect_page_vectors`, `_gather_page_candidates`, `_merge_candidates`, `_find_nearby_caption`, `_render_jpeg_thumbnail`, `extract_pdf_figures`), `src/chunk_me/services/parser.py`.
- **Multimodal Vision & Caching:** `src/chunk_me/services/llm/{base,gemini,openrouter}.py` (`VisionResult`, `VisionLLMProvider`, `generate_from_image` with per-attempt `timeout_seconds`), `src/chunk_me/services/vision_captioner.py` (`VisionCaptioner`, `_caption_with_fallback`, JSON Redis cache `figure_caption:v1:{sha256}` preserving model provenance + legacy plain-text fallback), `src/chunk_me/lifespan.py`.
- **Indexing, Retrieval, Profiler & API:** `src/chunk_me/services/indexing.py`, `src/chunk_me/services/retrieval/{sql,hydration,rerank_stage,service}.py` (threading `metadata_json`), `src/chunk_me/services/analyzer/{analyzer,calibration}.py`, `src/chunk_me/agents/profiler.py`, `src/chunk_me/api/v1/documents.py`, `src/chunk_me/middleware.py`, `scripts/seed_demo.py`.
- **Schemas & Frontend:** `src/chunk_me/schemas/{chunking,documents,profiler,retrieval}.py`, `src/chunk_me/core/config.py`, `frontend/src/api/{types,client}.ts`, `frontend/src/utils/pipelineConfig.ts`, `frontend/src/components/left-pane/{StrategyForm,HitlApprovalCard,IndexList,ProfilerCard,strategy-form/PreprocessingFields}.tsx`, `frontend/src/components/right-pane/{FigurePreview,ChunksInspector}.tsx`.
- **Tests:** `tests/unit/{test_figure_extractor,test_vision_captioner,test_figure_api,test_chunking_schemas,test_analyzer,test_documents_api}.py`, `tests/integration/{test_indexing_db,test_figures_db}.py`.

### 3. Applied Python / AI Engineering Patterns
- **Cross-Page Repeated-Logo Deduplication:** Tracks `xref` occurrence pages (only for `kept_any` size-valid rects), raw embedded stream SHA-256 (`doc.extract_image(xref)` deferred until after size/full-page filtering), and rendered thumbnail SHA-256 — dropping logos on `>2` pages and collapsing 2-page duplicates to the captioned copy.
- **Prompt Safety & Cost Guardrails:** Wraps filenames and nearby captions with `wrap_untrusted_context()` + `UNTRUSTED_CONTEXT_RULE`; reserves/reconciles cumulative Vision spend across fallback attempts via `DailyBudgetTracker`; records Langfuse `vision_figure_caption` generation spans with single `gen_span.end()` in `finally:`.
- **Graceful Partial-Failure Degradation:** Corrupt JSON Redis entries (`{...`), single corrupt crop renders, per-figure `429`/timeout/budget exhaustion, and transient caption DB commit errors all fall back cleanly (leaving `vision_description=NULL` for future retry when LLM fails, indexing `nearby_caption` text with `vision_described=False`, and completing the index `ready`).
- **Iframe-Safe Authenticated Media Lifecycle:** `fetchFigureBlobUrl` fetches with `Authorization: Bearer`, `FigurePreview` manages `AbortController` abort + `URL.revokeObjectURL` cleanup, resets `lightboxOpen` on prop change, handles `onError` on both `<img>` tags, wraps status badges in shared `Tooltip`, and renders the lightbox via `createPortal(..., document.body)` with capture-phase `Escape` dismissal.

### 4. Exact CLI Commands to Verify
```bash
uv run alembic upgrade head
uv run pytest tests/unit/test_figure_extractor.py tests/unit/test_vision_captioner.py tests/unit/test_figure_api.py tests/unit/test_chunking_schemas.py tests/unit/test_analyzer.py tests/unit/test_documents_api.py tests/unit/test_rate_limit.py tests/integration/test_indexing_db.py tests/integration/test_figures_db.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **3-Round Adversarial Review Payoff:** Live Playwright Round 1 caught a real `CRITICAL` CSP bug (`img-src 'self' data:;` blocking `blob:` images) that unit tests could never detect. Round 2 caught a subtle `HIGH` `MissingGreenlet` crash caused by `session.rollback()` expiring ORM attributes even under `expire_on_commit=False`. Round 3 caught a `MEDIUM` pooled DB connection held `idle in transaction` during external Vision calls (fixed via `await session.commit()` right after snapshotting).
- **Non-Blocking Nits (`LOW`) Logged:** `max_retries=3` × `vision_timeout_seconds=25s` can hold a semaphore slot during sustained outages; `FigurePreview.tsx` badge `Tooltip` can add `align="right"` and clear `blobUrl` inside `onError`; expanded `ProfilerCard.tsx` currently nests figure stats inside the `Pages` tile tooltip.
- **No Pre-Existing DB Backfill:** Pre-existing seeded Markdown demo documents remain unchanged (zero backfill migration); `scripts/seed_demo.py` exposes `persist_document_figures()` for future PDF demo assets.

### 6. Future Improvements
- **Seed a Diagram-Rich Demo PDF:** Add a real compact technical schematic PDF demo asset using `persist_document_figures()` so users can test `Figures ON vs OFF` immediately without uploading a file.
- **Cross-Document Demo Caption Reuse:** Reuse existing non-null `vision_description` rows from `is_demo=True` or same-session documents by `image_sha256` when Redis is cold or disabled.
- **Per-Model Total Vision Timeout Budget:** Pass a lower `max_retries=1` (or outer per-model deadline) when fallback Vision providers are configured to keep worst-case indexing latency tightly bounded.
- **[Done — M26] Filter Uncaptioned Source-Code & Callout Vector Boxes (`figure_extractor.py`):** `page.cluster_drawings()` captures large shaded monospace code-block backgrounds (~83% page height, just below `_FULL_PAGE_RATIO = 0.90`) as `vector` figures when slots remain in `max_figures=12`. In `experiments/2026-12-24-include-figures-v2-captions` (`b1/q10`, Run `b01dc44d-8a72-4ccc-8c8d-419011db6922`), uncaptioned `FIG-43-1` (PDF p. 43 / footer p. 42, `sh1106.py` listing — described by Vision as *"purely textual, with no graphical elements"*) ranked `#2` under FlashRank (`raw_rank=15 → final_rank=2`) and displaced the `Table 3` SPI0 continuation chunk (`MOSI`/`MISO`) to near-miss `final_rank=7`. Reject uncaptioned `vector` candidates that are simple background fills or exceed a high extracted-text density threshold inside their bounding box.
- **[Done — M26] Preserve Distinct Page/Caption Links for Reused Duplicate Artwork:** SHA-256 deduplication currently collapses identical images reused across two distinct sections (e.g., `Fig. 3` p. 20 PWM LED vs `Fig. 4` p. 31 Wireless LED; `Fig. 9` p. 38 SSD1306 vs `Fig. 10` p. 40 SH1106) into a single `DocumentFigure` row, dropping the second page's caption and `page_number`. Reuse cached `vision_description` by `image_sha256` at `$0` extra Vision cost while preserving separate figure chunks when captions/pages differ meaningfully.
- **[Done — M26] Decompose `figure_extractor.py` Below 600 Lines:** After adding side-margin and multi-line caption stitching (Case #8), extract caption geometry/stitching helpers (`_find_nearby_caption`, `_stitch_caption_lines`, `_matches_caption_column`, `_join_caption_parts`) into a sibling module (e.g., `figure_captions.py`) when next modifying figure extraction.

---

## Milestone 9: Document-Level Custom Instructions (General Prompt)

### 1. Architectural Decisions & Trade-offs
- **Nullable Document-Level Storage & `VARCHAR(32)` Alembic Revision:** Added nullable `documents.custom_instructions` (`TEXT`) via `alembic/versions/0008_document_custom_instructions.py` (using 28-char revision ID `0008_doc_custom_instructions` so it fits Postgres `alembic_version.version_num VARCHAR(32)`), preserving zero schema changes on `arena_runs`. Existing `arena_runs` rows with `config_a`/`config_b = NULL` naturally classify as `baseline`.
- **Demo Immutability & Session-Local Overrides:** `PATCH /api/v1/documents/{document_id}/instructions` validates `<= 2000` chars (trimmed, blank collapsed to `None`), enforces `is_demo=True OR session_id == current_session.session_id` scoping (`404` cross-session), and rejects `is_demo=True` documents with `403 Forbidden`. On the frontend, demo documents store session-local overrides in `localStorage` wrapped in `try/catch` with a `"Session-only (Demo doc)"` badge and `Reset` control.
- **Strict Retrieval Isolation & Subordinate Prompt Framing:** Excluded `use_custom_instructions` and `custom_instructions` from `SidePipelineConfig.retrieval_key()` so `Prompt A vs B` and `Doc Rules ON vs OFF` ablations share a single deduplicated retrieval call with the raw user `query`. Injected instructions at the end of `system_prompt` wrapped via `wrap_untrusted_context(..., tag="document_instructions")` so embedded closing tags cannot escape, explicitly subordinate to factual grounding and inline `[n]` citations. Updated `UNTRUSTED_JUDGE_DATA_RULE` so `<document_instructions>` rules can never override judge scoring or JSON schema.
- **Per-Side Resolution Precedence & Explicit `null` Semantics:** Standardized resolution precedence (`use_custom_instructions=False` -> `None`; non-empty side override -> side override; otherwise shared request/DB baseline) across both backend (`services/arena/instructions.py`) and frontend (`utils/docInstructions.ts`). Used `"custom_instructions" in request.model_fields_set` so API callers explicitly sending `{"custom_instructions": null}` or `""` skip the DB fallback rather than silently inheriting persisted rules.
- **Snapshotting, Retry Replay & Live Stream Parity:** Resolved effective `custom_instructions` snapshot onto `arena_runs.config_a` / `config_b` at run time (and client-side onto `workingRun.config_a`/`config_b` inside `useArenaStream.ts` so live cards, `RunConfigModal`, and `ExportEvalModal` match reloaded DB state identically). Side Retry preserves snapshotted instructions even when `request.config` overrides generation params, while full Rerun reads live doc rules + drawer state.
- **Evidence-First Judge Compliance Grading & Isolated Benchmarks SQL:** Added `instruction_violations: list[str]` to `_SingleSideJudgeOutput` with deterministic `answer_relevancy` caps (`0.85` for 1 violation, `0.75` for 2+) when `not expect_abstention` and `has_custom_instructions` is `True`, without modifying `faithfulness`. Extracted SQL benchmark aggregation out of `api/v1/arena.py` into `src/chunk_me/services/arena/benchmarks.py` with `instructions_filter: all | baseline | prompted` (raising `ValueError` on unknown values) and unfiltered `baseline_runs` / `prompted_runs` counts.

### 2. File Structure & Data Flow Walkthrough
- **Specs & Plans:** [spec.md](features/m09-document-instructions/spec.md), [plan.md](features/m09-document-instructions/plan.md), [milestone-09-document-instructions.md](plan/milestone-09-document-instructions.md).
- **Database & Migration:** `src/chunk_me/db/models.py` (`Document.custom_instructions`), `alembic/versions/0008_document_custom_instructions.py`.
- **Schemas & Safety:** `src/chunk_me/schemas/documents.py` (single source of truth for `MAX_CUSTOM_INSTRUCTIONS_CHARS = 2000`, `normalize_custom_instructions`, `UpdateInstructionsRequest`), `src/chunk_me/schemas/arena.py` (`InstructionsFilter`, `SidePipelineConfig` & `ArenaStreamRequest` fields, benchmark counts), `src/chunk_me/core/prompt_safety.py`.
- **Arena & Evaluator Services:** `src/chunk_me/services/arena/{instructions,prompts,repository,streaming,tracing,benchmarks,service,__init__}.py`, `src/chunk_me/services/evaluator/{prompts,evaluator}.py`. (Also extracted `format_retrieval_exception` and `run_parallel_retrieval_spans` into `streaming.py`, bringing `service.py` to `586L <= 600L`.)
- **API Routers:** `src/chunk_me/api/v1/documents.py` (`PATCH /documents/{id}/instructions`), `src/chunk_me/api/v1/arena.py` (thin delegate to `query_arena_benchmarks`).
- **Frontend:** `frontend/src/api/{types,client}.ts`, `frontend/src/utils/{docInstructions,pipelineConfig}.ts`, `frontend/src/components/ui/Tooltip.tsx` (`whitespace-pre-line`), `frontend/src/components/WorkbenchShell.tsx`, `frontend/src/components/left-pane/{DocumentInstructionsCard,LeftPane,useLeftPaneDocuments}.tsx`, `frontend/src/components/center-pane/{ArenaControls,ArenaRunCard,CenterArenaPane,ExportEvalModal,RunConfigModal,useArenaConfig,useArenaStream}.tsx`, `frontend/src/components/center-pane/pipeline-config/{GenerationSettingsSection,PipelineSettingsPanel}.tsx`, `frontend/src/components/right-pane/SessionBenchmarks.tsx`.
- **Tests:** `tests/unit/{test_document_instructions,test_arena_instructions,test_evaluator_judge,test_arena_api}.py`, `tests/integration/test_arena_benchmarks_db.py`.

### 3. Applied Python / AI Engineering Patterns
- **Single Source of Truth Normalization:** Consolidated `MAX_CUSTOM_INSTRUCTIONS_CHARS` and `normalize_custom_instructions` in `schemas/documents.py` and reused them across `schemas/arena.py`, `services/arena/{instructions,prompts,repository}.py`, and `services/evaluator/prompts.py`.
- **Defense-in-Depth Prompt Delimiting:** Escaped `</document_instructions>` closures in generator and judge prompts using `wrap_untrusted_context()` and tightened `UNTRUSTED_JUDGE_DATA_RULE`.
- **Clean Router-to-Service Layering:** Moved benchmark SQL (`_PROMPTED_SQL_PREDICATE`, `instructions_filter_clause`, `_build_leaderboard_sql`, `query_arena_benchmarks`) into `services/arena/benchmarks.py` with explicit `ValueError` validation instead of silent fallback.
- **Per-Side Tracing & Deduplicated UI Signals:** Collapsed paired `use_custom_instructions` + `custom_instructions` diffs into `doc_rules(on_vs_off)` in Langfuse trace names, propagated `"doc_rules"` tags to retry traces, and eliminated duplicate `Prompt A vs B` / `Doc Rules ON vs OFF` pills on `ArenaRunCard` via `omitRedundantDocRulePills()` while keeping `ArenaRunCard.tsx` at `597L <= 600L`.

### 4. Exact CLI Commands to Verify
```bash
uv run alembic upgrade head
uv run pytest tests/unit/test_document_instructions.py tests/unit/test_arena_instructions.py tests/unit/test_evaluator_judge.py tests/unit/test_arena_api.py tests/unit/test_arena_schemas.py tests/unit/test_arena_retry_side.py tests/unit/test_arena_streaming.py tests/unit/test_arena_eval_streaming.py tests/unit/test_arena_tracing_config.py tests/unit/test_arena_tracing_spans.py tests/unit/test_documents_api.py tests/unit/test_prompt_safety.py tests/integration/test_arena_benchmarks_db.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **3-Round Adversarial `/review` Payoff:** Round 1 (`6302a80`) caught 15 real issues including raw `</document_instructions>` interpolation, judge `instruction_violations` capping on unprompted baseline sides, `"no instruction violation"` note suppression, explicit `null` re-loading DB rules, asymmetric `Doc Rules: B only` switch toggling both sides ON, cramped `h-8` button wrapping at `1024x768`/`390x844`, and `service.py` exceeding `600L`. Round 2 (`ca17040`) caught live `workingRun` snapshot divergence in `useArenaStream.ts` and duplicate badges on `ArenaRunCard.tsx`. Round 3 verified `CLEAN PASS` with live Playwright across `1440x900`, `1024x768`, and `390x844`.
- **Non-Blocking Nits (`LOW`) Logged:** Add `use_custom_instructions` to `ExportEvalModal.tsx` `useMemo` deps (and reuse `resolveSideInstructions`); gate `RunConfigModal.tsx` `"Custom instructions"` display on `use_custom_instructions ?? true`; replace string post-filtering in `docInstructions.ts` with an `omitDocRuleDiffs` option in `pipelineConfig.ts`; track `filterDocId` in `SessionBenchmarks.tsx` to avoid a cancelled double-fetch on doc switch; upgrade `arena_doc_instructions_load_failed` log level to `warning` in `repository.py`; reuse `InstructionsFilter` in `frontend/src/api/client.ts`; add direct `ValueError` test for `instructions_filter_clause("invalid")`.

### 6. Future Improvements
- **Decompose `DocumentInstructionsCard` Mutation Ownership:** Move save/clear mutations into `useLeftPaneDocuments` and lift `activeDocInstructions` cleanly in `WorkbenchShell` to remove the `demoInstructionsVersion` counter.
- **Per-Side Prompt Override UX Polish:** Add an inline character counter inside `GenerationSettingsSection.tsx` override textareas, auto-expand `promptOpen` when loading an override externally, and show a compact `docRulesBadge` on collapsed `ArenaRunCard` rows.
- **Prompt Library Presets:** Allow saving custom reusable instruction templates across user-uploaded documents without altering baseline defaults.

---

## Milestone 10: 2D Embedding Space Visualization (Chunk & Query Vector Map)

### 1. Architectural Decisions & Trade-offs
- **Pure NumPy SVD 2D PCA (Zero New Dependencies / Zero DB Migrations):** Reuses existing `numpy` (`np.linalg.svd(..., full_matrices=False)`) to project 768-dimensional chunk embeddings onto 2 normalized principal components (`[-1, 1]`), safely capped at 1,000 chunks ordered by `(chunk_index, id)` with zero schema changes or Alembic migrations. Deterministic largest-magnitude sign flipping guarantees identical plot orientation across platforms and BLAS implementations.
- **Redis Projection Basis Caching (`proj:v1:{index_id}`):** Stores both the normalized 2D chunk points and the reusable PCA projection basis (`mean`, `components_2`, `scale`, `explained_variance_ratio`) for 24h. Query points reuse the existing 7-day Redis query-embedding cache (`embed_query`) and project into the identical coordinate space via `(q - mean) @ components_2.T / scale` with zero recomputation. Caches are evicted best-effort after commit on `DELETE /api/v1/indexes/{id}`, `POST /api/v1/indexes/{id}/retry`, and `DELETE /api/v1/documents/{id}`.
- **Fail-Open Read-Only Resilience:** Projection rate limiters (`projection` session + IP scopes) use `fail_closed=False` so Redis outages degrade cleanly to `InMemorySlidingWindowRateLimiter` while `DailyBudgetTracker` continues protecting uncached query embeddings. Raw SDK/network/timeout exceptions from `embed_query` degrade gracefully to `query_point=None` with a sanitized `query_warning` (never HTTP `500`), while letting `asyncio.CancelledError` propagate.
- **Shared Authorized Index Access (`services/index_access.py`):** Extracted `IndexNotFoundError`, `IndexNotReadyError`, `load_authorized_ready_index`, and `resolve_embedding_provider_for_index` into a single canonical module reused by `VectorProjectionService`, `HybridRetrievalService`, and `IndexingService`, guaranteeing tenant-isolation predicates (`is_demo=True OR session_id`) and provider routing stay consistent without cross-service coupling.
- **Fullscreen Map Navigation Modal:** Added a portal modal (`VectorMapFullscreenModal.tsx`) keeping the dialog continuously mounted during strategy switches, pairing a coordinate-transformed SVG `<clipPath>` plot (crisp constant marker/label sizes at any zoom level, minor graticule grid, cursor-anchored non-passive wheel zoom, thresholded drag-to-pan) with floating `Zoom out | % | Zoom in | Reset` controls and keyboard shortcuts (`+`/`-`, `0`, `Esc`).

### 2. File Structure & Data Flow Walkthrough
- **Feature Docs:** `docs/features/m10-vector-map/{spec,plan}.md`.
- **Backend Schemas:** `src/chunk_me/schemas/projection.py` (`VectorProjectionPoint`, `QueryProjectionPoint`, `VectorProjectionResponse`), re-exported in `src/chunk_me/schemas/__init__.py`.
- **Backend Services & Wiring:** `src/chunk_me/services/index_access.py` (canonical exceptions + auth/provider helpers), `src/chunk_me/services/projection.py` (`compute_pca_2d`, `project_query_vector`, `invalidate_projection_cache`, `VectorProjectionService`), `src/chunk_me/services/{indexing.py,retrieval/service.py}` (delegating to `index_access.py`), `src/chunk_me/lifespan.py` (`app.state.projection_service`).
- **Backend API:** `src/chunk_me/api/v1/indexes.py` (`GET /api/v1/documents/{document_id}/indexes/{index_id}/projection` + cache invalidation on `DELETE`/`POST /retry`), `src/chunk_me/api/v1/documents.py` (cache eviction on `DELETE /api/v1/documents/{id}`), `src/chunk_me/api/v1/router.py` (mounting `indexes.documents_router`).
- **Frontend:** `frontend/src/api/{types,client}.ts` (`getIndexProjection` with `fetch()` + `AbortSignal`), `frontend/src/components/WorkbenchShell.tsx` (passing `indexes`), `frontend/src/components/right-pane/RightTelemetryPane.tsx` (3-tab bar: `Inspector | Vector Map | Benchmarks`), `frontend/src/components/right-pane/VectorMap.tsx` (state, `scopedRun` isolation, `requestKey` gating, side/index switcher), `frontend/src/components/right-pane/VectorScatterPlot.tsx` (SVG scatter plot, hit targets, clamped tooltip, wheel zoom & drag pan), `frontend/src/components/right-pane/VectorPointDetailCard.tsx` (selected query/chunk metadata & score grid), `frontend/src/components/right-pane/VectorMapFullscreenModal.tsx` (fullscreen portal with map controls & shortcut rail).
- **Tests:** `tests/conftest.py` (`FakeRedis.set/delete`), `tests/unit/test_projection.py` (15 tests covering PCA math, edge cases, Redis caching/corruption/outage, raw provider errors, auth/validation/`404`/`409`/`200`, and delete/retry cache invalidation).

### 3. Applied Python / AI Engineering Patterns
- **Off-Thread NumPy Compute:** Raw `row.embedding` sequences pass straight into `asyncio.to_thread(compute_pca_2d, ...)` so neither float64 conversion nor SVD blocks the FastAPI event loop.
- **Edge-Case-Safe Linear Algebra:** Guards `0`, `1`, `2` (rank-1), `1D`, and identical/zero-variance vectors (`scale = max_abs if max_abs > 1e-12 else 1.0`) to guarantee zero `NaN`s or index errors.
- **Parent-Child Hydration Matching:** Registers both `source_chunk_id` (embedded child) and `chunk_id` (hydrated parent) when classifying Top-K and Near-Miss markers so hydrated hits highlight the exact child vectors in PCA space.
- **Synchronous Derived React State:** Replaces `useEffect`-delayed resets with render-time `scopedRun`, `activeSide`, `effectiveFallbackIndexId`, and `requestKey`-keyed cache state to prevent spurious 404 requests, stale flashes, and cross-document run leakage.
- **Accessible Map Interaction:** Uses `<svg role="group">` with shared interactive marker props (`focus-visible` stroke, `Enter`/`Space` activation, transparent `r=8..12` hit targets) and keeps the fullscreen modal portal mounted across strategy switches.

### 4. Exact CLI Commands to Verify
```bash
uv run pytest tests/unit/test_projection.py tests/unit/test_documents_api.py tests/unit/test_retrieval_api.py tests/unit/test_retrieval_rerank_integration.py tests/integration/test_hybrid_retrieval.py tests/integration/test_indexing_db.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **3-Round Adversarial `/review` Payoff:** Round 1 (`ebf7cce`) caught tab-label clipping (`Run Inspec...`) at `1440x900`/`1024x768`/`390x844` via live Playwright, decomposed the initial 791-line `VectorMap.tsx` into 3 focused components, fixed `fail_closed=True` contradicting Redis fail-open behavior, and extracted `services/index_access.py`. Round 2 (`f8ccde1`) caught raw SDK/network errors escaping `embed_query` (HTTP `500` instead of `query_warning`), stale cross-document `selectedRun` leakage on document switches, `<svg role="img">` hiding interactive buttons, and duplicate `IndexNotFoundError` definitions. Round 3 returned `CLEAN PASS` across all 3 reviewers.
- **Post-Review Fullscreen UX & Blink Fix:** Added the fullscreen portal modal (`bec4e9a`) with zoom/pan/reset navigation, then caught and fixed a strategy-switch blink (`aaff9a3`) where gating the modal on `currentData` unmounted the dialog during refetches (verified via live Playwright `MutationObserver`: `detached: false`, `sameNode: true`).
- **Non-Blocking Nits (`LOW`) Logged:** Disable the `Retry` button / show spinner while retrying from an error state in `VectorMap.tsx`; add a dedicated test asserting `DELETE /api/v1/documents/{document_id}` evicts child `proj:v1:{index_id}` keys *(Done — M25)*; add `role="tablist"` / `role="tab"` / `aria-selected` semantics in `RightTelemetryPane.tsx`; simplify `get_projection_service` fallback construction in `indexes.py` to match `get_indexing_service`.

### 6. Future Improvements
- **Cross-Pane Chunk Jump:** Clicking a Top-K or Near-Miss marker in the Vector Map can switch to `Inspector` and scroll directly to that chunk card in `ChunksInspector`.
- **Optional Non-Linear Projection Mode:** Add opt-in cosine-distance neighborhood or UMAP view for corpora where the first two linear PCA axes capture a low share of variance.
- **Demo Arena Run Pre-Seed / Live Dual-Strategy Smoke:** Seed a read-only demo Arena run (or fixture) so live Playwright smoke tests also exercise Query diamond, dashed Top-K links, Near-Miss amber markers, and Side A/B switching without billable LLM calls.

---

## Milestone 22: Hybrid Agent Governance Rebuild & Empirical Process Metrics

### 1. Architectural Decisions & Trade-offs
- **2.5-Tier Hybrid Governance vs. 4-Tier Org Chart:** Rejected a separate LLM "Executive/CEO" layer, remote `story/*`/`task/*` branch sprawl, and mandatory per-task private journals. Preserved `chunk_me`'s existing `feat/<id>-<slug>` -> `staging` -> PR to `main` flow with `Human Owner = Executive`, `Main Coordinator = Tech Lead`, `Specialized Subagents = Stateless Workers` (`Workspace: "share"` for disjoint parallel slices), and the upgraded `review` skill as `Independent Overseer`.
- **Shift-Left Deterministic Enforcement:** Moved syntactic anti-cheat (`# noqa`, `@pytest.mark.skip/skipif`, bare `except: pass`, `@ts-ignore/@ts-nocheck`, `eslint-disable`, `as any`, `.skip()/.only()`), secret-file read/edit bans (`.env`/`.env.prod`/`.env.local`, excluding `.example`/`.sample`/`.template`), destructive git/SQL guards, and direct pushes to `main`/`master` out of LLM prompts into zero-token `PreToolUse` hooks.
- **Git-Ignored Fail-Open Telemetry (`.agent-metrics/`):** Chose append-only local JSONL (`events.jsonl` + `runs.jsonl`) under git-ignored `.agent-metrics/` so high-frequency passive hook logs never cause PR noise or merge conflicts. All hook writes are fail-open (never blocking tools on I/O errors) and redact `Bearer` tokens, API keys (`sk-`, `AIza`, `ghp_`), embedded URI credentials (`scheme://user:pass@`), and secret env assignments.
- **Small-N Statistical Process Control (SPC):** Because a solo repository ships a few features per week, `scripts/agent_metrics.py gaps` treats `P0` events (`TAMPERING`, `.env` access attempts, escaped defects) as immediate `N >= 1` triggers and reserves `P1`/`P2` process tuning for recurring patterns across 3–5 shipped features.

### 2. File Structure & Data Flow Walkthrough
- **Ignore Rules:** `.gitignore` adds `.agent-metrics/`.
- **Hooks (`.agents/hooks/` & `.agents/hooks.json`):**
  - `_common.py` (stdlib-only): shared `FORBIDDEN_PACKAGES`, guarded `repo_root()` (requires `AGENTS.md` or `.agents/` before trusting `payload["cwd"]`), `split_shell_segments`, `extract_command_substitutions` (covering `$(...)`, backticks, and unquoted `<(...)`/`>(...)`), `tokenize`, `basename`, `is_secret_env_name`, `strip_redirection_syntax`, and `extract_command`.
  - `_metrics.py` (stdlib-only): fail-open, secret-redacted `emit_event()` tagging `ts`, `branch`, and `protocol_version="v1-hybrid"` with `CHUNKME_AGENT_METRICS_DISABLED` / `CHUNKME_AGENT_METRICS_DIR` test isolation.
  - `pre_edit_guard.py`: blocks `.env*` edits inside/outside repo root, normalizes `..` paths, checks directive comments on raw text and code patterns on comment-stripped text (exempting `tests/unit/test_agent_hooks.py`), enforces PEP 503 underscore dep parity (`sentence_transformers`), and emits `hook_deny`.
  - `pre_command_guard.py`: skips leading git global flags (`-C`, `-c`, `--no-pager`, etc.), blocks force-push variants (`-uf`, `--force-with-lease=`, `--force-if-includes`, `+refspec`), inspects substitutions before segment splitting, blocks `sh`/`bash -c` wrappers, handles space-separated/leading/glued `<.env` redirections (skipping `<<`/`<<<` heredocs), blocks `base64`/`strings`/`diff`/`xxd`/`od` on `.env*`, blocks destructive SQL (`DROP DATABASE|TABLE|SCHEMA`), and emits `hook_deny`.
  - `stop_ruff_check.py`: emits `stop_lint_fail` on forced continuation.
  - `post_command_metrics.py`: passive `PostToolUse` observer registered as `chunkme-command-metrics` in `.agents/hooks.json`, logging `gate_run` outcomes (`ruff`, `mypy`, `pytest`, `npm_build`, `npm_test`, or unattributed `gate_chain` on chained failures) using last-match exit-code parsing.
- **Governance Skills & Rubric:**
  - `.agents/skills/start-issue/SKILL.md`: 4-role contract-boundary Worker Roster, Atomic Task Contract, model routing, max 2 retry budget before Root-Cause Audit, and Legacy Handoff authorship rule (outgoing agent vs. Overseer on `TAMPERING`).
  - `.agents/skills/review/SKILL.md` & `references/critic-rubric.md`: semantic `ANTI_CHEAT` audit, mandatory Anti-Bureaucracy Clause, max 2 clause-cited Tech Lead appeals, 3rd-iteration Root-Cause Audit (`worker_fault` vs. `spec_fault`), and Step 5 `record-review` invocation.
  - `.agents/skills/ship/SKILL.md`: Step 7 `record-ship` invocation with `--auto-scope-drift-from-plan`.
- **Empirical Metrics CLI & Tests:**
  - `scripts/agent_metrics_core.py`: Pydantic v2 models, PEP 695 generic `_load_jsonl`, `extract_planned_files` (including root filenames), `compute_scope_drift`, `-m --first-parent` `mine_git_baseline`, per-feature deduplicated `compute_summary` (8-KPI scorecard excluding `gate_chain` from per-tool stats), and priority-tiered `detect_gaps`.
  - `scripts/agent_metrics.py`: focused CLI wrapper (`baseline`, `record-review`, `record-ship`, `summary`, `gaps`).
  - `tests/unit/test_agent_hooks.py` & `tests/unit/test_agent_metrics.py`: 130 unit tests covering hook rules, exemptions, redaction, fail-open writes, `stop_lint_fail`, `repo_root()`, PR-merge baseline mining, drift deduplication, and SPC diagnostics.

### 3. Applied Python / AI Engineering Concepts
- **Stdlib-Only Fast Hooks:** Every `.agents/hooks/*.py` script executes under system `python3` with zero `.venv` or third-party dependencies.
- **Raw vs. Comment-Stripped Static Matching:** Directive comments (`# noqa`, `@ts-ignore`, `@ts-nocheck`, `eslint-disable`) match raw text while code patterns (`as any`, `skip`, `except: pass`, `os.environ`, `EventSource`) match comment-stripped text to prevent prose false positives.
- **PEP 695 Generics & Modular Decomposition:** `_load_jsonl[ModelT: BaseModel]` eliminates duplicated JSONL loaders, and splitting `scripts/agent_metrics_core.py` from `scripts/agent_metrics.py` keeps the CLI layer concise and cleanly typed under `mypy --strict`.
- **Deterministic Anti-Cheat + Semantic Overseer Split:** Hooks guarantee 100% enforcement of regex-detectable shortcuts at zero token cost so LLM reviewers focus on semantic bugs, spec gaps, and security edge cases.

### 4. Exact CLI Commands to Verify
```bash
uv run pytest tests/unit/test_agent_hooks.py tests/unit/test_agent_metrics.py -v
uv run ruff check . && uv run ruff check .agents/hooks
uv run ruff format --check . && uv run ruff format --check .agents/hooks
uv run mypy .
uv run pytest -v
cd frontend && npm run build
uv run python scripts/agent_metrics.py --help
uv run python scripts/agent_metrics.py baseline
uv run python scripts/agent_metrics.py summary
uv run python scripts/agent_metrics.py gaps
git check-ignore -v .agent-metrics/events.jsonl
```

### 5. Agent's Critical Reflection & Trade-offs
- **3-Round Adversarial `/review` + Option A Payoff:** Fresh read-only reviewers caught real defects across all 3 rounds — global git flag bypasses, unquoted `$(...)`/backticks splitting prematurely, `<(...)`/`>(...)` process substitutions, space-separated/leading/glued `<.env` redirections, outside-repo `.env` edits, `..` path traversal, embedded URI credential leaks, missing `-m --first-parent` on PR merges, `gate_chain` polluting per-tool gap checks, and scope-drift dropping review-only features. Round 3 escalated cleanly on 2 `MEDIUM` `SECURITY` edge cases (`worker_fault`), fixed in Option A (`701f7fe`) with all 460 tests green.
- **Live Dogfooding Caught a Real Anti-Cheat Event:** During Round 1 refactoring, the newly installed `pre_edit_guard.py` immediately blocked a `# noqa: E402` shortcut in `scripts/agent_metrics.py` and logged it automatically to `.agent-metrics/events.jsonl`, confirming both enforcement and passive telemetry work end-to-end.
- **Known Shell-Parser Limitation:** Regex/tokenizer-based shell inspection is strong defense-in-depth for agent accidents, not a full POSIX AST parser (e.g., variable indirection like `f=.env; cat $f` cannot be statically resolved without runtime sandboxing). Keep terminal sandboxing as the primary boundary.

### 6. Future Improvements
- **Trend-Window SPC Rules:** Once `N >= 10` shipped features accumulate in `.agent-metrics/runs.jsonl`, add rolling-window comparisons (last 5 vs. prior 5 features) to `scripts/agent_metrics_core.py` to measure protocol tuning ROI empirically.
- **Optional Pre-Commit Mirror:** Mirror key `pre_edit_guard.py` anti-cheat checks in a lightweight local git pre-commit hook for human-edited commits.
- **Cross-Protocol Comparison Table:** Extend `agent_metrics.py summary` with a side-by-side table comparing `v0-baseline` vs. `v1-hybrid` (and future `v2-*` revisions).

---

## Milestone 23: NotebookLM / Gemini-Inspired Compact UI Redesign

### 1. Architectural Decisions & Trade-offs
- **Charcoal Dark Single Theme (Paper Light Removed):** Initially scaffolded dual-theme (`Charcoal Dark` + `Paper Light` + `ThemeToggle` + `utils/theme.ts`), then removed `Paper Light` at the user's explicit request (`bdf6eb1`) to consolidate `frontend/src/index.css` into one grouped `:root` block with `color-scheme: dark` (`--bg-canvas: #131314`, `--bg-pane: #1E1F20`, `--bg-elevated: #28292A`, `--bg-pill: #2F3134`). This eliminates theme-drift bugs, reduces CSS bundle weight (`60.07 kB` / `10.83 kB` gzipped), and keeps every surface calibrated for long technical reading sessions.
- **Open Floating Center Arena vs. Boxed Shell:** Removed visual outer borders around the Center Arena (`5943edc`) so runs float directly on `--bg-canvas`, while keeping interactive controls (`Config`, `Batch`, `Clear`, `Suggest Questions`) crisp and bordered, and the prompt composer elevated (`rounded-3xl`, `--bg-pane`).
- **Distinct 3-Tier Visual Hierarchy in Arena Feed:** Separated run elements (`660bb1c`) into three unmistakable visual tiers: pure hairline `ArenaFeedDivider` separators (no pill/box/border), hollow outlined action pills (`ArenaControls`, `SuggestedQuestionsBar`), and filled borderless `rounded-[20px]` cards (`ArenaBatchGroupCard`, `ArenaRunCard`).
- **Popup-Button Sidepanels vs. Inline Spoilers:** Transformed heavy sidepanel workflows (`Documents`, `Indexed Strategies`, etc.) into compact arrowless tactile buttons opening `SectionModal` popups (`1a69b1d`, `900b13a`), while keeping quick-glance diagnostics (`Document structure` in `ProfilerCard` and `Latency Waterfall` in `LatencyBreakdown`) as inline spoilers for one-click access.
- **2-Column Citation Grid & Non-Clickable Telemetry Readout:** Expanded `Retrieved Chunks` (`ChunksInspector.tsx`) into a 2-column grid for denser side-by-side verification, and converted the header admin usage telemetry readout (`$0.00 / $5.00 · N docs`) from a misleading interactive element to a static non-clickable readout (`85f8a8a`).
- **Architectural Isometric Monochrome Logo:** Redesigned `ChunkMeLogo` (`frontend/src/components/ui/ChunkMeLogo.tsx`) and `frontend/public/favicon.svg` (`75fbedc`) as a 30° isometric cube mark with restrained CSS-only hover separation and vector core reveal.
- **Zero Backend / API / SSE / CSP Churn:** Scoped strictly to `frontend/` plus docs and the UI/UX review rubric (72 frontend files + 4 doc/rubric files). Zero backend Python, Alembic, `frontend/src/api/types.ts`, or SSE changes; `frontend/index.html` keeps zero inline executable scripts to preserve `script-src 'self'` CSP compliance.

### 2. File Structure & Data Flow Walkthrough
- **Design Tokens & Brand Assets:**
  - `frontend/src/index.css`: single grouped `:root` Charcoal Dark palette, typography scale, scrollbar styling, and logo hover animation rules (`color-scheme: dark`).
  - `frontend/index.html` & `frontend/public/favicon.svg`: updated monochrome isometric SVG favicon with zero inline scripts.
  - `frontend/src/components/ui/ChunkMeLogo.tsx`: animated isometric `ChunkMeLogo` mark used in `Header.tsx` and `LoginGate.tsx`.
  - `.agents/skills/review/references/ui-ux-rubric.md`: updated rubric matching Charcoal Dark single-theme, visual calm, and open-canvas hierarchy.
- **Shell, Modals & Navigation Primitives:**
  - `frontend/src/App.tsx`, `frontend/src/components/Header.tsx`, `frontend/src/components/LoginGate.tsx`, `frontend/src/components/WorkbenchShell.tsx` (adds `inert={!leftOpen}` / `inert={!rightOpen}` focus isolation on collapsed panes).
  - `frontend/src/components/ui/SectionModal.tsx` (portal-mounted modal with `event.defaultPrevented` Escape guard), `ConfirmModal.tsx` (WCAG AA contrast on `#fb7185` destructive button), `CopyButton.tsx`, `Tooltip.tsx`.
- **Left Pane & Custom Hooks:**
  - `frontend/src/components/left-pane/LeftPane.tsx`, `DocumentSelector.tsx`, `IndexList.tsx` (`Escape` `stopPropagation` inside inline editors/controls), `ProfilerCard.tsx` (inline `Document structure` spoiler), `DocumentInstructionsCard.tsx`, `HitlApprovalCard.tsx`, `StrategyForm.tsx`, `strategy-form/PreprocessingFields.tsx`, `strategy-form/StrategySpecificFields.tsx`.
  - `frontend/src/components/left-pane/useLeftPaneDocuments.ts`: extracted active-index polling logic out of `LeftPane.tsx`.
- **Center Arena & Drawers:**
  - `frontend/src/components/center-pane/CenterArenaPane.tsx`, `ArenaHistoryList.tsx` (`px-7 sm:px-6` mobile edge-handle clearance), `ArenaFeedDivider.tsx`, `ArenaBatchGroupCard.tsx`, `ArenaRunCard.tsx`, `StreamColumn.tsx`, `SuggestedQuestionsBar.tsx`, `useSuggestedQuestions.ts`, `ModelSelect.tsx`.
  - `frontend/src/components/center-pane/ArenaControls.tsx`: prioritizes `isCleanBaseline && !strategyDiffPill` ahead of `activePills.length` so `Clean Baseline` / `Defaults` badges remain truthful (`a5b3164`).
  - `frontend/src/components/center-pane/PipelineConfigDrawer.tsx`, `BatchRunnerPanel.tsx` (`Escape` handler + `role="dialog"`), `BatchScorecard.tsx`, `RunConfigModal.tsx`, `ExportEvalModal.tsx` (`createPortal`), `SaveBenchmarkReportModal.tsx`, plus `batch-runner/*` and `pipeline-config/*` sub-components.
- **Right Telemetry Pane & Results / Presets:**
  - `frontend/src/components/right-pane/RightTelemetryPane.tsx`, `ChunksInspector.tsx` (2-col citation grid), `EvalVerdictCard.tsx`, `FigurePreview.tsx`, `LatencyBreakdown.tsx` (inline spoiler), `SessionBenchmarks.tsx`, `VectorMap.tsx`, `VectorMapFullscreenModal.tsx`, `VectorPointDetailCard.tsx`, `VectorScatterPlot.tsx`.
  - `frontend/src/components/presets/ManagePresetsModal.tsx`, `PresetBar.tsx`.
  - `frontend/src/components/results/ResultsReportPage.tsx`, `SavedReportsDirectory.tsx`, `ReportHeaderActions.tsx`, `ReportKpiStrip.tsx`, `ReportConclusionsCard.tsx`, `TrialInspectorTable.tsx`, `PublishBenchmarkReportModal.tsx`, and `charts/*` (`chartHelpers.ts` + 7 chart components).
  - `frontend/src/utils/safeMarkdown.tsx`.

### 3. Applied Frontend / UI Engineering Concepts
- **Single-Source Semantic CSS Variables:** Every surface, border, text tier, and accent token resolves from one `:root` Charcoal Dark table, preventing ad-hoc hex drift across Workbench, Login, and Results routes.
- **Accessible Focus & Escape Layering:** Collapsed sidepanels use `inert` so keyboard focus never enters hidden panes; nested `Escape` handlers call `stopPropagation()` and `SectionModal` respects `event.defaultPrevented`; `ExportEvalModal` mounts via `createPortal(..., document.body)` to avoid `< lg` `z-10` stacking-context traps.
- **Baseline-First Status Honesty:** `ArenaControls` checks `isCleanBaseline && !strategyDiffPill` before counting default parameter pills so users always see an unambiguous green `Clean Baseline` / `Defaults` indicator when testing baseline RAG configs.
- **WCAG AA Tinted Contrast & GPU-Composited Micro-Motion:** Switched `ConfirmModal` destructive button text to `text-[var(--bg-canvas)]` on `#fb7185` for AA contrast, and limited `ChunkMeLogo` hover animation to transform/opacity transitions.
- **Responsive Edge Clearance:** Applied `px-7 sm:px-6` across `CenterArenaPane` and `ArenaHistoryList` so mobile (`390×844`) sidepanel edge handles never overlap run cards.

### 4. Exact CLI Commands to Verify
```bash
uv run pytest tests/unit/test_static_serving.py tests/unit/test_health.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Iterative Scope Pivot (Dual Theme -> Charcoal Dark):** Building `Paper Light` first clarified that maintaining two calibrated themes across charts, vector scatter plots, and translucent modals added complexity without clear payoff for a dark-first technical workbench; removing it (`bdf6eb1`) simplified CSS and eliminated theme-flash concerns.
- **3-Round Adversarial `/review` Payoff:** Round 1 (`cc97a3f`) caught real accessibility and layering bugs (`IndexList` Escape bubbling, collapsed pane focusability, `ConfirmModal` AA contrast, `ExportEvalModal` stacking trap, mobile edge-handle overlap, `BatchRunnerPanel` Escape/`role="dialog"`, and inline polling inside `LeftPane.tsx`). Round 2 (`a5b3164`) caught a dead `Clean Baseline` branch masked by default `describeActiveCustomizations` pills in `ArenaControls.tsx` and synced M23 docs. Round 3 returned **0 blocking findings** across `spec-code-reviewer`, `architecture-critic`, and `ui-ux-reviewer` with live Playwright verification.
- **Ship E2E Verification Note:** Local `SERVE_STATIC=true` FastAPI + HTTP/API pre-flight (`/api/v1/health`, `/results`, `/data/results.json`, `/`, `POST /api/v1/auth/login` -> `200`, `GET /api/v1/documents` -> `200`) and Playwright MCP Chromium checks on `/results` (`1440×900`, `1024×768`, `390×844`) and `/` login gate (`1440×900`, `390×844`) passed with zero console/page/5xx errors, `rgb(19, 19, 20)` canvas, `color-scheme: dark`, zero theme-toggle buttons, and zero horizontal overflow. Playwright MCP's sandboxed VM omits `require`/`import()`, so interactive authenticated Workbench verification relied on Round 3 `ui-ux-reviewer`'s live Playwright pass on the identical app code (`a5b3164`).

### 6. Future Improvements
- **[Done — M26] Portal-Mount `SaveBenchmarkReportModal`:** Mirror `ExportEvalModal`'s `createPortal(..., document.body)` pattern for consistent stacking on `< lg` viewports.
- **[Partially Done — 500880b updated favicon/apple-touch-icon; og-image.png pending] Regenerate Raster Brand Assets:** Update `favicon-*.png`, `apple-touch-icon.png`, and `og-image.png` to match the new architectural isometric `frontend/public/favicon.svg`.
- **[Done — M26] Shared Custom-Instructions Pill Clarity:** Distinguish active shared custom instructions from `Clean Baseline` inside `ArenaControls` when no other retrieval/generation knobs differ from defaults.
- **Automate M23 Checks Under Milestone 21:** Fold Charcoal Dark single-theme, modal `Escape` layering, `Clean Baseline` pill state, and responsive overflow checks into the planned Vitest + Playwright CI suite.


---

## Milestone 24: PostgreSQL Query, Index & Storage Optimization

### 1. Architectural Decisions & Trade-offs
- **HNSW Vector Index Eligibility + Iterative Scans:** Kept `ix_chunks_embedding_hnsw` instead of dropping it for a B-tree scan so ANN scaling remains intact as corpora grow. Removed `, id ASC` and `ROW_NUMBER()` from the inner `dense_top` CTE so PostgreSQL can match the HNSW index, tie-breaking in the outer `dense_candidates` CTE over `candidate_k` rows. Added transaction-scoped `SET LOCAL hnsw.iterative_scan = relaxed_order` on dense/hybrid retrieval queries so `WHERE index_id = :index_id` filtering cannot silently truncate recall below `candidate_k`.
- **Snapshot-Only `raw_table_markdown` Stripping (Zero Spec Churn):** Retained `raw_table_markdown` inside `chunks.metadata_json` (preserving `docs/SPEC.md` and M14 chunker/indexing tests) and stripped it via shallow metadata dict copies in `snapshot_payload` and `retrieval_trace_output` (`src/chunk_me/services/arena/tracing.py`) to stop cascading 8 KB+ table blobs into `arena_runs`, `benchmark_reports`, and Langfuse traces.
- **Persisted Generated `documents.has_cleaned_text` + Eager `UPDATE ... RETURNING`:** Added a PostgreSQL `GENERATED ALWAYS AS (...) STORED` boolean column (`has_cleaned_text`) and mapped `Document.__mapper_args__` via `@declared_attr.directive` returning `{"eager_defaults": True}` so deferring `cleaned_raw_text` on metadata queries and updating `custom_instructions` never triggers `MissingGreenlet` or silently resets `has_cleaned_text` to `False` after `commit()`.
- **Single-Pass Arena Benchmarks SQL:** Collapsed 4 separate SQL round-trips (6 table scans + repeated TOAST JSONB decompressions) into one `WITH base_runs AS MATERIALIZED` query using `CROSS JOIN LATERAL (VALUES ...)` for Side A/B unpivoting and a subquery-wrapped `UNION ALL` for PostgreSQL `ORDER BY` compatibility.
- **Grace-Windowed Checkpoint Cleanup:** Precomputed `DocumentFeatures` before `graph.ainvoke(...)` in `ProfilerAgent.start_profile` so full `raw_text` is never serialized into LangGraph checkpoints. Added immediate best-effort thread cleanup on approve/dismiss/delete/index-creation plus periodic `purge_orphaned_checkpoints` enforcing `min_age_seconds=900` so in-flight uploads executing on the separate autocommit `psycopg` pool before committing `documents.profiler_thread_id` are never pruned.
- **Neon Observability & Safe Migration Rollout:** Enabled `pg_stat_statements` on both Neon `dev` and `production`; applied Alembic `0009_db_optimization_indexes` on `dev` only (leaving `production` DDL migration for manual release execution).

### 2. File Structure & Data Flow Walkthrough
- **Schema & Migration:**
  - `src/chunk_me/db/models.py`: added `Document.has_cleaned_text_flag`, `@declared_attr.directive` `__mapper_args__`, `inspect(self).unloaded`-safe `Document.has_cleaned_text`, 10 targeted FK/composite/partial indexes, and removed redundant/unused `index=True` flags.
  - `alembic/versions/0009_db_optimization_indexes.py`: adds `documents.has_cleaned_text`, drops 12 redundant/zero-scan/unfiltered indexes (including full `ix_chunks_tsv_gin`), creates 10 optimized indexes (including partial GIN `ix_chunks_tsv_gin`), with symmetric `downgrade()`.
- **Retrieval, Benchmarks & Tracing:**
  - `src/chunk_me/services/retrieval/sql.py`: splits dense legs into `dense_top` + `dense_candidates`; deduplicates `websearch_to_tsquery` and `ts_rank_cd` once per sparse leg (`strict_query`/`strict_top`, `relaxed_query`/`relaxed_top`).
  - `src/chunk_me/services/retrieval/service.py`: executes `SET LOCAL hnsw.iterative_scan = relaxed_order` when `retrieval_mode != "sparse_only"`.
  - `src/chunk_me/services/arena/benchmarks.py`: single-pass `_SINGLE_PASS_BENCHMARKS_SQL` returning tagged `overview`/`model`/`strategy` rows with exact filter/rounding/zero-run parity.
  - `src/chunk_me/services/arena/tracing.py`: `_strip_chunk_snapshot_bloat` removes `raw_table_markdown` inside `snapshot_payload` and `retrieval_trace_output` without mutating source `RetrievedChunk` instances.
- **TOAST Deferral & Lifecycle Cleanup:**
  - `src/chunk_me/api/v1/documents.py`: defers `raw_text`, `cleaned_raw_text`, `page_map`, `cleaned_page_map` (opt-in `include_raw_text=True` solely for `suggest_document_questions`) and runs `_cleanup_checkpoint_thread_best_effort` post-commit across `approve_document_index`, `dismiss_document_profiler`, `delete_document`, and `create_document_index`.
  - `src/chunk_me/api/v1/indexes.py` & `src/chunk_me/services/indexing.py`: uses `selectinload(DocumentIndex.document).load_only(Document.id, Document.is_demo)` for index mutations; defers `DocumentFigure.image_bytes` and fetches bytes only for figures lacking cached `vision_description`.
  - `src/chunk_me/services/results/builder.py` & `src/chunk_me/services/projection.py`: defers heavy `Document` TOAST columns when assembling report payloads and slices `func.left(Chunk.content, 512).label("content")` in 2D PCA projection.
  - `src/chunk_me/agents/profiler.py`, `src/chunk_me/core/cleanup.py`, & `src/chunk_me/lifespan.py`: precomputes features before checkpointing, adds `delete_checkpoint_threads` and grace-windowed `purge_orphaned_checkpoints` (guarded by `to_regclass('public.checkpoints')`), and enables `purge_checkpoints=True` in `lifespan.py`.
- **Docs & Tests:**
  - `docs/plan/milestone-24-db-performance-optimization.md`, `docs/features/m24-db-performance-optimization/{spec,plan}.md`, `docs/PLAN.md`.
  - `tests/unit/test_db_optimization.py`, `tests/integration/test_db_optimization_db.py`, and updated SQL constant assertions in `tests/unit/test_arena_api.py`.

### 3. Applied Python / PostgreSQL / AI Engineering Concepts
- **Async SQLAlchemy `defer()` / `load_only()` + `eager_defaults=True`:** Combines PostgreSQL `GENERATED ALWAYS ... STORED` flags with `@declared_attr.directive def __mapper_args__(cls)` (`UPDATE ... RETURNING`) and `inspect(self).unloaded` checks to keep metadata queries lightweight without `MissingGreenlet` or post-commit stale flags.
- **`pgvector` HNSW Iterative Scans:** Isolates `ORDER BY embedding <=> :vec LIMIT :k` from tie-breaking window functions and scopes `hnsw.iterative_scan = relaxed_order` per transaction via `SET LOCAL`.
- **Single-Pass SQL Materialization & Unpivoting:** Uses `MATERIALIZED` CTE + `CROSS JOIN LATERAL (VALUES ...)` to scan TOASTed JSONB columns once per request instead of 6 times across 4 queries.
- **Dual-Pool Race Safety:** Protects autocommit `psycopg` LangGraph checkpoint writes against concurrent `asyncpg` orphan sweeps using a `HAVING MAX((checkpoint->>'ts')::timestamptz) < :cutoff` grace window.

### 4. Exact CLI Commands to Verify
```bash
uv run alembic upgrade head
uv run pytest tests/unit/test_db_optimization.py tests/integration/test_db_optimization_db.py tests/unit/test_arena_api.py tests/integration/test_arena_benchmarks_db.py tests/integration/test_hybrid_retrieval.py tests/integration/test_indexing_db.py tests/integration/test_figures_db.py tests/integration/test_profiler_postgres.py tests/unit/test_documents_api.py tests/unit/test_cleanup.py tests/unit/test_projection.py tests/unit/test_profiler_agent.py tests/unit/test_arena_tracing_spans.py tests/integration/test_results_db.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **3-Round Adversarial `/review` Payoff:** Round 1 (`f853759`) caught a real `HIGH` concurrency race where `purge_orphaned_checkpoints` lacked a grace window and could delete active uploads' LangGraph checkpoints before `documents.profiler_thread_id` committed, plus missing cleanup in `create_document_index` and live SQL/integration test gaps. Round 2 (`e9ccd53`) caught a subtle `HIGH` SQLAlchemy 2.0 bug where default `eager_defaults="auto"` expires `Computed(..., persisted=True)` columns after `UPDATE`, silently returning `has_cleaned_text=False` on `PATCH /documents/{id}/instructions` — fixed via `@declared_attr.directive` `eager_defaults=True` (satisfying both `RUF012` and `mypy --strict` without `# noqa`). Round 3 returned **`ZERO FINDINGS`** across both `spec-code-reviewer` and `architecture-critic`.
- **Small-Corpus HNSW Planner Behavior:** `EXPLAIN (ANALYZE, BUFFERS)` on Neon `dev` (2,356 chunks) confirmed sparse CTEs hit `ix_chunks_tsv_gin` (`0.026 ms`) and single-pass benchmarks scan `arena_runs`/`documents` once, while the dense leg currently prefers `Seq Scan` because the largest test index comprises ~32% of the table; HNSW engages automatically at larger multi-document scale.
- **[Resolved — Verified live on Neon production] Release Gate:** Alembic `0009_db_optimization_indexes` has been applied to Neon `dev` only and must be run on Neon `production` during release.

### 6. Future Improvements
- **Review `pg_stat_statements` After Production Traffic:** Re-run Neon's `list_slow_queries`, `outliers`, and `calls` checks after 1–2 weeks of real traffic to validate top queries and HNSW crossover threshold.
- **Scalar Cost/Strategy Mirror Columns on `arena_runs`:** Mirror `strategy_a`/`strategy_b`, `rerank_cost_usd`, and `has_custom_instructions` out of TOASTed `retrieval_a`/`retrieval_b` if benchmark dashboard latency grows past ~50 ms on large sessions.
- **Deduplicated Table-Markdown Sidecar:** If KV table chunk counts push `chunks.metadata_json` storage significantly higher, move `raw_table_markdown` out of per-row chunk metadata into a deduplicated table/document store.

---

## Milestone 25: Test Suite Optimization & Dead `sse_demo` Removal

### 1. Architectural Decisions & Trade-offs
- **Dead Milestone 1 Route Removal (`sse_demo.py`):** Deleted the unused `src/chunk_me/api/v1/sse_demo.py` endpoint and `tests/unit/test_sse_demo.py`, removed the `include_demo_routes` toggle from `build_api_v1_router()` (`router.py`) and `create_app()` (`main.py`), and preserved rate-limit and GZip-skips-SSE test coverage via minimal inline test-only routes (`/api/v1/_test/rl` and `/api/v1/_test/sse`).
- **Session-Scoped Integration Infrastructure (`tests/integration/conftest.py`):** Shared one `AsyncEngine`, `async_sessionmaker`, `psycopg` LangGraph checkpoint pool (`ensure_checkpoint_tables`), and Redis client across all 8 integration test modules using `pytest-asyncio` `loop_scope="session"`, eliminating repeated pool teardown and order-dependent skips while adding a strict `APP_ENV=production` safety guard anchored to `_REPO_ROOT / ".env"` (with `.strip()` on URL env vars and `hide_password=True` redaction in failure/skip logs).
- **Zero-Sleep Determinism & Collection Hygiene:** Converted `tests/unit/test_agent_hooks.py` from ~124 Python subprocess spawns to in-process hook entry calls plus a 2-command CLI smoke test, lazy-imported `deepeval` in `tests/evals/test_rag_golden.py` so default collection avoids importing it, replaced wall-clock sleeps with `asyncio.Event` barriers or `asyncio.sleep(0)`, shrunk oversized PDF/vector/matrix inputs, and halved the Redis sliding-window expiry test wait from `2s` to `1s`.
- **Hardened Contract Pins & Real `results` Repository Coverage:** Replaced tautological M14/M15 hash assertions in `tests/unit/test_chunking_schemas.py` with frozen pre-M14 canonical JSON SHA-256 hex digest literals across all 4 strategies. Replaced `_InMemoryReportStore` in `tests/unit/test_results_api.py` with a fail-loud `_FakeResultsSession` exercising real `src/chunk_me/services/results/repository.py` SQL generation, visibility predicates (`" OR "`), `LIMIT` slicing, and owner/admin/anon/other access control.
- **LSP-Compliant Shared Test Doubles:** Consolidated strict `SpySpan`/`SpyTrace`/`SpyObservability` (exact `SpanHandle`/`TraceHandle`/`ObservabilityClient` signatures, `get_trace_url`/`resolve_trace_url` gated on `enabled`), `StubProfilerAgent` (matching `ProfilerAgent`), `FakeScalarResult`, and `FakeAsyncSession` into `tests/conftest.py`, aligned `DummyEmbeddingProvider` in `tests/unit/reranker_fixtures.py` to `EmbeddingProvider` length invariants, and removed unused dead test builders (`make_document`, `make_index`).

### 2. File Structure & Data Flow Walkthrough
- **Specs, Plans & Issue:** GitHub Issue #16, [milestone-25-test-suite-optimization.md](plan/milestone-25-test-suite-optimization.md), [spec.md](features/m25-test-suite-optimization/spec.md), [plan.md](features/m25-test-suite-optimization/plan.md), [PLAN.md](PLAN.md).
- **Deleted Files:** `src/chunk_me/api/v1/sse_demo.py`, `tests/unit/test_sse_demo.py`, `tests/unit/test_document_instructions.py` (merged into `test_documents_api.py`).
- **Production Changes:** [router.py](../src/chunk_me/api/v1/router.py), [main.py](../src/chunk_me/main.py).
- **New & Consolidated Test Infrastructure:** [tests/integration/conftest.py](../tests/integration/conftest.py), [tests/conftest.py](../tests/conftest.py), [arena_fixtures.py](../tests/unit/arena_fixtures.py), [evaluator_fixtures.py](../tests/unit/evaluator_fixtures.py), [reranker_fixtures.py](../tests/unit/reranker_fixtures.py).
- **Refactored Suites:** All 8 `tests/integration/test_*.py` modules (`loop_scope="session"`, shared helpers, deterministic reranker stub in `test_hybrid_retrieval.py`), [test_rag_golden.py](../tests/evals/test_rag_golden.py), and 41 unit test modules (bench, arena, eval, OpenRouter, retrieval, reranking, DB optimization, hooks, config, health, rate limit, budget, documents, results, static serving, projection, figures, table compressor, vision captioner).

### 3. Applied Python / Testing Engineering Patterns
- **`pytest-asyncio` `loop_scope="session"` Resource Sharing:** Aligns fixture and module event-loop scopes (`pytestmark = pytest.mark.asyncio(loop_scope="session")`) so asyncpg, psycopg, and Redis clients remain safely reusable across integration modules.
- **Deterministic Concurrency Barriers (`asyncio.Event`):** Verifies semaphore concurrency caps (`embedding_concurrency=2` across 3 batches, `LLMListwiseReranker` `concurrency=2`) without flaky wall-clock sleeps.
- **Fail-Loud In-Memory SQL Doubles:** `_FakeResultsSession` raises `NotImplementedError` on unexpected compiled SQL queries and asserts `" OR "` visibility filtering rather than silently returning `None` or unfiltered rows.
- **Frozen Pre-M14 Digest Pins:** Hardcoded 64-character SHA-256 hex digests prevent accidental `compute_config_hash()` drift when adding opt-in fields.

### 4. Exact CLI Commands to Verify
```bash
uv run pytest tests/unit/test_health.py tests/unit/test_rate_limit.py tests/unit/test_static_serving.py tests/unit/test_results_api.py tests/unit/test_budget.py tests/unit/test_embeddings.py tests/unit/test_agent_hooks.py tests/unit/test_chunking_schemas.py tests/unit/test_documents_api.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v
cd frontend && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **Size & Speed Gains:** Commit diff vs `main` is `66 files changed, 4,579 insertions(+), 7,234 deletions(-)` (**-2,655 net LOC**); test suite shrunk from **25,628 -> 22,976 LOC (-10.3%)**. Full `uv run pytest` runtime dropped from **68.94s -> 35.95s** (~48% faster, **48.15s** in verbose mode), and unit suite runtime dropped from **13.04s -> ~7s** (~46% faster).
- **3-Round Adversarial `/review` Payoff:** Round 1 (`09a8aa5`) caught a gutted `test_budget.py` fail-closed test, a 2-batch semaphore blind spot in `test_embeddings.py`, an assertionless hook test in `test_agent_hooks.py`, a CWD-relative `.env` production guard in `tests/integration/conftest.py`, silent `None` fallthrough in `_FakeResultsSession`, unused `tests/conftest.py` builders, and duplicate `SpyObservability` / non-LSP `DummyEmbeddingProvider` doubles. Round 2 (`24d01fe`) caught rate-limiting 503 shadowing `require_daily_budget` 503 in `test_budget.py`, missing happy-path `DELETE /api/v1/documents/{id}` cache-eviction coverage and raw-list `scalars()` return in `test_documents_api.py`, unredacted DB/Redis URLs in integration error messages, `SpyObservability.get_trace_url()` drift, and private `_timeout_seconds` mutation in `test_retrieval_rerank_integration.py`. Round 3 returned **`CLEAN PASS`** (0 blocking findings, 1 minor `LOW` nit).
- **Zero Production RAG Changes:** All changes outside dead `sse_demo` removal are confined to tests and docs; baseline-first defaults, `config_hash` logic, and DB schema are untouched.

### 6. Future Improvements
- **[Done — M26] Align `SpyObservability.start_trace()` When `enabled=False`:** Return a no-op `TraceHandle(None, None)` instead of an active `SpyTrace` so disabled-mode tests mirror `ObservabilityClient(None)` strictly (`architecture-critic` Round 3 `LOW` nit).
- **Deferred Low-ROI Test Polish:** Consolidate mock JSON builders in `bench_fixtures.py` / `test_bench_{client,sse,runner}.py`, share a `presets_db` fixture in `test_presets_api.py`, trim minor duplication across `test_analyzer.py`, `test_hydration.py`, and `test_query_generator.py`, and switch `test_vision_captioner.py`'s local `_FakeRedis` to `tests/conftest.py::FakeRedis`.

---

## Milestone 26: PDF Figure Extraction RAG Quality Fix & Reliability / UX / CI Hardening

### 1. Architectural Decisions & Trade-offs
- **Track A — Figure Extraction RAG Quality Fix & Modularity (`M15` Follow-Up):**
  - **Caption Helper Extraction (`figure_captions.py`):** Extracted caption regexes, placement tolerances, and multi-line stitching helpers behind a narrow `CaptionRect(Protocol)` so `figure_extractor.py` stays `< 600L` (`598L`) with zero circular imports.
  - **Uncaptioned Dense Text/Code Vector Filter:** Rejects uncaptioned `vector` drawing clusters exceeding extracted-text density thresholds (`weighted_chars >= 280`, `text_area_ratio >= 0.25 and weighted_chars >= 120`, or `line_count >= 6 and weighted_chars >= 100 and _is_simple_background_box`), fixing the regression where `FIG-43-1` (`sh1106.py` listing) displaced `Table 3` SPI0 data into **Near-Miss Chunks**. Captioned diagrams and sparse/zero-text vector boxes are always preserved.
  - **Caption-Aware Artwork Deduplication:** Preserves distinct `DocumentFigure` rows when identical `image_sha256` artwork is reused across distinct captions (both cross-page within `<= 2` pages and same-page via `(digest, normalized_caption)` keying), while continuing to suppress repeating margin logos (`> 2` pages) and uncaptioned duplicates.
  - **In-Document Vision Caption Reuse (`VisionCaptioner.caption_document_figures()`):** Seeds known descriptions from any DB-persisted figure sharing `image_sha256`, calls `caption_figure()` at most once per unique uncached hash, and fans out results via `_persist_safely` even with `redis_client=None`. Removed redundant `_FigureSnapshot` in `IndexingService._build_figure_drafts()` (`575L`) and propagated whitespace-normalized DB descriptions across siblings even when `vision_captioner=None`.
- **Track B — Reliability, Frontend UX & CI Hardening (Zero Schema Migrations):**
  - **SSE Clean-EOF Truncation Guard (`M19`):** Added `done_received` tracking in `SseRunAccumulator` (flushing bare `event: done\n\n` and empty `data:` frames in `consume_sse_lines()`) and retry-on-premature-EOF in `RagBenchClient.stream_arena_run()`.
  - **Idempotent Trace Cleanup (`M20`):** Extracted `make_end_trace_once()` in `src/chunk_me/services/arena/streaming.py` and attached `add_done_callback` in both `stream_run()` and `stream_retry_side()` (`service.py` `597L`), closing traces on pre-coordinator retrieval `asyncio.CancelledError` and unstarted-task cancellation without double-ending.
  - **Frontend Route, Async Race, Layout & Pill Fixes (`M18`, `M20`, `M23`, `M9`):** Added `safeDecodePathSegment` in `App.tsx`, `isMountedRef` + `reqSeq` guards in `useResultsReportLoader.ts` (resetting mutation flags on navigation), `[overflow-wrap:anywhere]` without overriding `break-words` in `ReportHeaderActions.tsx` + `ResultsReportPage.tsx` error alert wrapping + `empty:hidden` on the action pill wrapper, `createPortal(..., document.body)` in `SaveBenchmarkReportModal.tsx`, `"Custom Prompt"` / `"Customized"` pill clarity across `pipelineConfig.ts` / `ArenaControls.tsx`, and `use_custom_instructions ?? true` gating in `RunConfigModal.tsx`.
  - **Test Double & CI Guardrails (`M25`, `M8A`):** Aligned `SpyObservability(enabled=False).start_trace()` to return `TraceHandle(None, None)`, replaced `_SpyCaptioner` in `test_db_optimization.py` with real `VisionCaptioner` + `_FakeVisionProvider`, and added Alembic `upgrade head` -> `downgrade base` -> `upgrade head` round-trip plus `npm run lint:boundaries` to `.github/workflows/ci.yml`.

### 2. File Structure & Data Flow Walkthrough
- **Specs & Plans:** [milestone-26-figure-quality-and-hardening.md](plan/milestone-26-figure-quality-and-hardening.md), [spec.md](features/m26-figure-quality-and-hardening/spec.md), [plan.md](features/m26-figure-quality-and-hardening/plan.md), [PLAN.md](PLAN.md).
- **Track A Backend:** [figure_captions.py](../src/chunk_me/services/figure_captions.py) *(new, 177L)*, [figure_extractor.py](../src/chunk_me/services/figure_extractor.py) *(598L)*, [vision_captioner.py](../src/chunk_me/services/vision_captioner.py) *(505L)*, [indexing.py](../src/chunk_me/services/indexing.py) *(575L)*.
- **Track B Backend & CI:** [sse.py](../src/chunk_me/bench/sse.py) *(156L)*, [client.py](../src/chunk_me/bench/client.py) *(624L)*, [streaming.py](../src/chunk_me/services/arena/streaming.py) *(435L)*, [service.py](../src/chunk_me/services/arena/service.py) *(597L)*, [ci.yml](../.github/workflows/ci.yml).
- **Frontend:** [App.tsx](../frontend/src/App.tsx), [useResultsReportLoader.ts](../frontend/src/components/results/useResultsReportLoader.ts), [ReportHeaderActions.tsx](../frontend/src/components/results/ReportHeaderActions.tsx), [ResultsReportPage.tsx](../frontend/src/components/results/ResultsReportPage.tsx), [SaveBenchmarkReportModal.tsx](../frontend/src/components/center-pane/SaveBenchmarkReportModal.tsx), [ArenaControls.tsx](../frontend/src/components/center-pane/ArenaControls.tsx), [RunConfigModal.tsx](../frontend/src/components/center-pane/RunConfigModal.tsx), [pipelineConfig.ts](../frontend/src/utils/pipelineConfig.ts).
- **Tests:** [conftest.py](../tests/conftest.py), [test_figure_extractor.py](../tests/unit/test_figure_extractor.py), [test_vision_captioner.py](../tests/unit/test_vision_captioner.py), [test_figures_db.py](../tests/integration/test_figures_db.py), [test_bench_sse.py](../tests/unit/test_bench_sse.py), [test_arena_tracing_spans.py](../tests/unit/test_arena_tracing_spans.py), [test_db_optimization.py](../tests/unit/test_db_optimization.py).

### 3. Applied Python / Frontend / AI Engineering Patterns
- **Structural Protocol Boundary (`CaptionRect`):** Decouples caption matching geometry from PyMuPDF/candidate dataclasses without circular imports or `Any` casts.
- **Idempotent Task-Completion Guard (`make_end_trace_once` + `add_done_callback`):** Closes observability handles exactly once even if an `asyncio.Task` is cancelled before entering its `try/finally` block.
- **Leader/Sibling SHA-256 Deduplication:** Executes Vision LLM captioning once per unique image digest per document and fans out results safely with zero Redis dependency.
- **Tailwind v4 Wrapping & Empty-Container Hygiene:** `[overflow-wrap:anywhere]` without conflicting `break-words` ensures intrinsic `min-content` shrinking inside flex layouts; `empty:hidden` prevents empty bordered pill artifacts.

### 4. Exact CLI Commands to Verify
```bash
uv run pytest tests/unit/test_figure_extractor.py tests/unit/test_vision_captioner.py tests/unit/test_bench_sse.py tests/unit/test_bench_client.py tests/unit/test_arena_tracing_spans.py tests/unit/test_db_optimization.py tests/integration/test_figures_db.py -v
uv run ruff check .
uv run ruff format --check .
uv run mypy .
PUBLIC_BASE_URL="" uv run pytest -q --tb=short
cd frontend && npm run lint:boundaries && npm run build
```

### 5. Agent's Critical Reflection & Trade-offs
- **3-Round Adversarial `/review` Payoff:** Round 1 (`48fa82d`) caught bare `event: done\n\n` skipping `apply_event()` in `consume_sse_lines()`, whitespace-only `existing_description` bypassing sibling reuse in `indexing.py`, `_SpyCaptioner` mock drift in `test_db_optimization.py`, `finally` spinner races in `useResultsReportLoader.ts`, Tailwind v4 `break-words` overriding `[overflow-wrap:anywhere]`, and a real `716px` horizontal overflow on `ResultsReportPage.tsx`'s `390x844` error banner. Round 2 (`549f7b5`) caught the unstarted `coordinator_task` cancellation race in `arena/service.py` (fixed via `make_end_trace_once()` + `add_done_callback`) and `seen_hashes_on_page` dropping same-page reused artwork with distinct captions. Round 3 returned **`CLEAN PASS`** across all 3 axes (`ui-ux-reviewer` passed live Playwright in R2 with `0` findings; `0` blocking findings overall).
- **Zero Migrations / Baseline-First Preserved:** `include_figures` stays opt-in (`false` by default); canonical `config_hash` and DB schema are untouched.
- **Pre-Existing Local `.env` Test Caveat:** `tests/unit/test_static_serving.py` picks up `PUBLIC_BASE_URL` when set in a developer's local `.env`; running with `PUBLIC_BASE_URL=""` yields `518 passed, 1 skipped`.

### 6. Future Improvements
- **Remove Redundant `seen_page_keys` Pre-Filter (`figure_extractor.py`):** Let `groups_by_hash` perform same-page `(digest, normalized_caption)` deduplication directly so identical same-page entries pick the largest `area` instead of first-seen (`architecture-critic` & `spec-code-reviewer` Round 3 `LOW` nits).
- **Deduplicate Sibling Reuse Helper (`vision_captioner.py`):** Extract `_persist_and_build_reused_result()`, align returned `vision_model` with persisted `resolved_model` when `existing_model` is `None`, and propagate Redis `cache_source` to siblings.
- **Expand Edge-Case Test Coverage:** Add FR-2 branch 2/3 & uncaptioned duplicate tie-break cases in `test_figure_extractor.py`, plus an `end_calls` counter assertion on `SpyTrace` across retrieval `CancelledError`/`Exception` and unstarted task cancellation.
- **Supersede Concurrent Publish on Delete (`useResultsReportLoader.ts`):** Increment `requestSeqRef.current` when starting `handleConfirmDeleteReport` so an in-flight publish response cannot overwrite `document.title` before route cleanup runs.


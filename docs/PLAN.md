# IMPLEMENTATION PLAN: ChunkMe — Master Index & Architecture (Milestones 1–26)

This document is the master index and cross-cutting architecture reference for **ChunkMe**, aligned with [SPEC.md](SPEC.md) and [AGENTS.md](../AGENTS.md). Detailed per-milestone blueprints live under [docs/plan/](plan/).

**Working Rule:** Execute strictly **one Milestone at a time**. At the end of each Milestone, run all quality gates (`ruff`, `mypy --strict`, `pytest`), append an entry to [DEV_LOG.md](DEV_LOG.md), and wait for developer review before starting the next Milestone.

---

## 0. Architecture Overview & Cross-Cutting Contracts

### 0.1 Repository Layout
The Python backend lives at the repository root (matching `pyproject.toml` using `uv_build` and `src/chunk_me/`), and the React SPA lives under `frontend/`:

```text
chunk_me/
├── .agents/                      # Hooks, scoped domain rules & skills (rag-design, rag-run, review, ship, etc.)
├── .env.example
├── .gitignore                    # Secrets, venvs, caches, IDE, Node/ONNX artifacts, .agent-metrics/
├── .python-version               # 3.12
├── AGENTS.md
├── Dockerfile                    # Multi-stage single container (M7)
├── docker-compose.yml            # Postgres+pgvector, Redis, optional --profile observability Langfuse
├── pyproject.toml                # uv_build, ruff, mypy --strict, pytest-asyncio
├── uv.lock
├── alembic.ini
├── alembic/
├── docs/
│   ├── DEPLOYMENT.md
│   ├── DEV_LOG.md
│   ├── ENGINEERING_CHALLENGES.md
│   ├── PLAN.md                   # Master index & cross-cutting contracts (this file)
│   ├── RAG_CONFIG_SPEC.md        # User-tunable RAG config & experimentation playbook
│   ├── SPEC.md
│   ├── features/                 # Per-feature implementation specs & plans
│   └── plan/                     # Milestone blueprints (M9, M10, M12, M15, M17–M26)
├── experiments/                  # Git-tracked CLI benchmark runs & _template/ (M19)
├── scripts/
│   ├── agent_metrics.py          # Empirical agent governance metrics & SPC gap CLI (M22)
│   ├── agent_metrics_core.py     # Core Pydantic models, git baseline mining, KPI rollups & SPC diagnostics (M22)
│   ├── entrypoint.sh             # Production container entrypoint
│   ├── rag_bench.py              # CLI RAG benchmark runner (M19)
│   └── seed_demo.py              # Pre-seeded read-only demo docs (M4+)
├── src/
│   └── chunk_me/
│       ├── __init__.py
│       ├── main.py               # FastAPI app factory
│       ├── lifespan.py           # Startup/shutdown orchestration (DB, Redis, checkpointer, cleanup)
│       ├── middleware.py         # CORS, security headers, request logging
│       ├── spa.py                # Static SPA serving, robots/sitemap & HTML meta injection
│       ├── core/                 # Config, logging, DB, Redis, JWT auth, rate-limit, budget, model catalog
│       ├── db/                   # SQLAlchemy 2.0 async models & figure helpers
│       ├── schemas/              # Pydantic v2 schemas & Discriminated Unions
│       ├── services/             # Parsing, spatial cleanup, KV tables, figures, chunking, embeddings, retrieval, reranking, projection, presets, LLM, evals, results
│       ├── bench/                # CLI benchmark schemas, HTTP/SSE client, estimator, runner & analysis (M19)
│       ├── agents/               # LangGraph Ingestion Profiler Agent & HITL graph
│       ├── observability/        # Langfuse tracing helpers
│       └── api/
│           └── v1/               # FastAPI routers
├── tests/
│   ├── conftest.py
│   ├── unit/
│   ├── integration/
│   └── evals/                    # DeepEval golden dataset suite
└── frontend/                     # Vite + React 19 + TS + Tailwind v4
```

### 0.2 Core PostgreSQL Schema Summary
Introduced cleanly via Alembic across 9 migrations (`0001` initial schema, `0002` ablation configs, `0003` M14 cleaned text, `0004` M18 benchmark reports, `0005` custom index names & config presets, `0006` arena batch metadata, `0007` M15 document figures, `0008` M9 custom instructions, and `0009` M24 DB optimization indexes & `documents.has_cleaned_text` generated flag; Milestones 8, 10, 11, 12, 13, 16, 19, 20, 21, 22, 23, 25, and 26 require zero new database tables):

| Table | Purpose | Key Columns & Indexes |
| :--- | :--- | :--- |
| `documents` | Normalized extracted text & structural metadata for uploaded or seeded files | `id (UUID PK)`, `session_id (str nullable, indexed)`, `is_demo (bool)`, `filename`, `content_type`, `byte_size`, `sha256`, `raw_text (TEXT)`, `cleaned_raw_text (TEXT nullable, M14)`, `page_map (JSONB)`, `cleaned_page_map (JSONB nullable, M14)`, `features (JSONB)`, `profiler_thread_id (str nullable)`, `custom_instructions (TEXT nullable, M9)`, `expires_at (timestamptz nullable)`, `created_at` |
| `document_figures` | Extracted PDF figure thumbnails & cached Vision descriptions (M15) | `id (UUID PK)`, `document_id (FK -> documents CASCADE, indexed)`, `figure_id (str(32))`, `page_number (int)`, `source_type (raster\|vector)`, `image_sha256 (str(64), indexed)`, `media_type`, `image_bytes (BYTEA)`, `width`, `height`, `nearby_caption (TEXT nullable)`, `vision_description (TEXT nullable)`, `vision_model (str nullable)`, `created_at` |
| `document_indexes` | One indexed strategy configuration per `(document_id, config_hash)` | `id (UUID PK)`, `document_id (FK -> documents CASCADE)`, `config_hash (str(64))`, `name (str(120) nullable)`, `strategy (str)`, `config (JSONB)`, `status (pending\|running\|ready\|failed)`, `total_chunks`, `embedded_chunks`, `error_message`, `created_at`, **UNIQUE `(document_id, config_hash)`** |
| `chunks` | Text chunks, parent-child links, 768-dim embeddings, and full-text search vector | `id (UUID PK)`, `index_id (FK -> document_indexes CASCADE)`, `document_id (FK -> documents CASCADE)`, `parent_chunk_id (UUID self-FK nullable)`, `chunk_level (standard\|parent\|child)`, `chunk_index (int)`, `content (TEXT)`, `token_count (int)`, `page_number (int nullable)`, `section_path (str nullable)`, `metadata_json (JSONB)`, `embedding (vector(768) nullable)`, `tsv (TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED)` |
| `arena_runs` | Persisted single-turn Arena evaluations, retrieval telemetry, metrics, and judge verdicts | `id (UUID PK)`, `session_id (str nullable)`, `document_id (FK)`, `mode (model_comparison\|strategy_comparison\|ablation)`, `query (TEXT)`, `index_a_id`, `index_b_id (nullable)`, `model_a`, `model_b`, `retrieval_a (JSONB)`, `retrieval_b (JSONB nullable)`, `response_a (TEXT)`, `response_b (TEXT)`, `metrics_a (JSONB)`, `metrics_b (JSONB)`, `eval_result (JSONB nullable)`, `config_a (JSONB nullable)`, `config_b (JSONB nullable)`, `batch_id (str(64) nullable, indexed)`, `batch_index (int nullable)`, `batch_size (int nullable)`, `langfuse_trace_id (str nullable)`, `created_at` |
| `benchmark_reports` | Self-contained persisted RAG benchmark snapshots & Markdown conclusions for `/results/{id}` (M18) | `id (UUID PK)`, `slug (str(80) unique nullable)`, `session_id (str nullable, indexed)`, `is_public (bool, indexed)`, `title (str(200))`, `document_filename (str(255))`, `experiment_meta (JSONB)`, `payload_json (JSONB)`, `conclusions_md (TEXT)`, `created_at`, `updated_at` |
| `config_presets` | Document-agnostic reusable `chunking` and `pipeline` configuration presets | `id (UUID PK)`, `session_id (str nullable, indexed)`, `is_public (bool, indexed)`, `kind (chunking\|pipeline, indexed)`, `name (str(120))`, `description (TEXT)`, `config (JSONB)`, `created_at (indexed)`, `updated_at` |

- **Chunk Indexing Strategy:**
  - Partial HNSW index: `CREATE INDEX ix_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) WHERE embedding IS NOT NULL;` (keeps `parent` chunks with `embedding IS NULL` out of the vector index).
  - GIN index on `tsv`: `CREATE INDEX ix_chunks_tsv_gin ON chunks USING gin (tsv);`.
  - B-tree index on `(index_id, chunk_level)` for fast scoped filtering before/within RRF CTEs.

### 0.3 Critical Technical Decisions & Gotchas
1. **Two Postgres Drivers (`asyncpg` vs `psycopg`)**:
   - SQLAlchemy 2.0 async uses `asyncpg` (`postgresql+asyncpg://...`).
   - `langgraph-checkpoint-postgres` (`AsyncPostgresSaver`) uses `psycopg` (`postgresql://...`).
   - `Settings` exposes `database_url` (validated for `asyncpg`) plus a derived `checkpoint_database_url` property converting `postgresql+asyncpg://` -> `postgresql://` and preserving Neon `sslmode=require`.
2. **Neon Postgres & Upstash Redis ($0/mo Serverless Readiness)**:
   - Neon suspends idle compute: configure SQLAlchemy `pool_pre_ping=True`, `pool_recycle=300`, small pool sizes (`pool_size=5`, `max_overflow=5`), and explicit SSL handling when `sslmode=require` is present.
   - Upstash uses TLS (`rediss://`): `redis.asyncio.from_url()` handles `rediss://` natively when URL validation allows both `redis://` and `rediss://`.
3. **Hugging Face Spaces Iframe Auth & Streaming**:
   - HF Spaces embeds apps inside an iframe where third-party cookies are blocked -> use **`Authorization: Bearer <jwt>`** returned by `/api/v1/auth/login` and stored in browser `sessionStorage` / `localStorage`.
   - Native browser `EventSource` cannot send `Authorization` headers or `POST` JSON bodies -> the frontend uses native `fetch()` + `ReadableStream` SSE parsing.
   - Avoid `X-Frame-Options: DENY` when `ALLOW_IFRAME_EMBEDDING=true`.
4. **FlashRank ONNX Without PyTorch Bloat**:
   - Run `Ranker` inference via `await asyncio.to_thread(...)` so the FastAPI event loop never blocks.
   - Store weights in configurable `FLASHRANK_CACHE_DIR` and pre-download `ms-marco-MiniLM-L-12-v2` at Docker build time so cold starts require zero runtime model downloads.
5. **Strict `mypy --strict` Compliance**:
   - Wrap untyped third-party libraries (`pymupdf`, `flashrank`, `deepeval`) inside thin, strictly typed service adapters. Add per-module `[[tool.mypy.overrides]]` in `pyproject.toml` **only** for external packages lacking `py.typed` stubs — never relax strictness on `src/chunk_me/`.

---

## 1. Milestone Index

| Milestone | Status | Scope | Plan File |
| :--- | :--- | :--- | :--- |
| **Milestone 1** | Done | Project Skeleton, Tooling, Auth & Async FastAPI Foundation | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 2** | Done | Polymorphic Chunking Engine, DB Schema & Async Ingestion Pipeline | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 3** | Done | Hybrid Search (RRF), Parent-Child Hydration & FlashRank Reranking | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 4** | Done | LangGraph Ingestion Profiler Agent (HITL), Demo Seed & Frontend Shell | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 5** | Done | Dual-Mode Parallel Arena, Multiplexed SSE & Chat UI | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 6** | Done | Observability (Langfuse), Live & Offline Evals & Telemetry UI | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 7** | Done | Production Hardening & $0/mo Single-Container Deployment | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 8** | Done | Retrieval Near-Miss Inspector ("Cutoff Line"), Golden Eval Export & Langfuse Trace Enrichment | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 9** | Done | Document-Level Custom Instructions (General Prompt) | [milestone-09-document-instructions.md](plan/milestone-09-document-instructions.md) |
| **Milestone 10** | Done | 2D Embedding Space Visualization (Chunk & Query Vector Map) | [milestone-10-vector-map.md](plan/milestone-10-vector-map.md) |
| **Milestone 11** | Done | Synthetic Test Query Generator & Batch Evaluation Suite Runner | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 12** | Planned | Client-Side Chunk Highlighting in ChunksInspector | [milestone-12-chunk-highlighting.md](plan/milestone-12-chunk-highlighting.md) |
| **Milestone 13** | Done | Profiler Agent Audit, Calibration & Risk-Aware HITL Hardening | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 14** | Done | Spatial PDF Cleanup (10-Page DBSCAN), Dot-Leader Normalization & Key-Value Table Compression | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 15** | Done | PDF Figure Extraction & Cached Multimodal Vision Indexing | [milestone-15-figure-vision-indexing.md](plan/milestone-15-figure-vision-indexing.md) |
| **Milestone 16** | Done | Configurable Reranker Selection (Lazy LRU ONNX Registry & Table-Aware LLM Listwise Reranker) | — *(see [DEV_LOG.md](DEV_LOG.md))* |
| **Milestone 17** | Needs Discussion | Permission-Aware RAG (RBAC & Pre-Retrieval Metadata Filtering — high risk / open design decisions) | [milestone-17-permission-aware-rag.md](plan/milestone-17-permission-aware-rag.md) |
| **Milestone 18** | Done | Persisted Benchmark Reports, `/api/v1/results` API & `/results/{id}` Analytics UI | [milestone-18-benchmark-reports.md](plan/milestone-18-benchmark-reports.md) |
| **Milestone 19** | Done | CLI RAG Benchmark Runner & `rag-design` / `rag-run` Experiment Skills | [milestone-19-cli-rag-bench.md](plan/milestone-19-cli-rag-bench.md) |
| **Milestone 20** | Done | Codebase Modular Refactoring — Decompose Oversized (>600L) Backend, Frontend & Test Modules | [milestone-20-modular-refactoring.md](plan/milestone-20-modular-refactoring.md) |
| **Milestone 21** | Planned | Automated Frontend Test Suite (Vitest + Playwright E2E Smoke) & Cloud Run Proxy Client-IP Observability | [milestone-21-frontend-tests-proxy-observability.md](plan/milestone-21-frontend-tests-proxy-observability.md) |
| **Milestone 22** | Done | Hybrid Agent Governance Rebuild (Hardened Hooks, Overseer Review) & Empirical Process Metrics | [milestone-22-agent-governance-metrics.md](plan/milestone-22-agent-governance-metrics.md) |
| **Milestone 23** | Done | NotebookLM / Gemini-Inspired Compact UI Redesign (Charcoal Dark Single Theme, Floating Panes & Open Arena Canvas, Popup-Button Sidepanels, Architectural Isometric Logo & Full-App Visual Calm) | [milestone-23-notebooklm-ui-redesign.md](plan/milestone-23-notebooklm-ui-redesign.md) |
| **Milestone 24** | Done | PostgreSQL Query, Index & Storage Optimization (HNSW `iterative_scan`, Single-Pass Benchmarks SQL, TOAST Deferral, Alembic `0009` Index Hygiene & Checkpoint Cleanup) | [milestone-24-db-performance-optimization.md](plan/milestone-24-db-performance-optimization.md) |
| **Milestone 25** | Done | Test Suite Optimization (Shared Integration Engine, In-Process Hooks, Dedup/Parametrize, Real Results Repo Coverage) & Dead `sse_demo` Removal | [milestone-25-test-suite-optimization.md](plan/milestone-25-test-suite-optimization.md) |
| **Milestone 26** | Planned | PDF Figure Extraction RAG Quality Fix & Reliability / UX / CI Hardening (Vector Code-Box Filter, Reused-Artwork Captions, `figure_captions.py` Split, SSE EOF & Frontend/CI Bugfixes) | [milestone-26-figure-quality-and-hardening.md](plan/milestone-26-figure-quality-and-hardening.md) |

---

## 2. Deferred V2 / Scale-Out Backlog

Former items from the retired `docs/IMPROVEMENTS.md` deferred until scale or product scope requires them:

| ID | Deferred Item | Target Area | Revisit Trigger |
| :--- | :--- | :--- | :--- |
| `IMP-17` | External distributed worker queue (ARQ / Redis Streams) & external TTL cron | `src/chunk_me/services/indexing.py`, `src/chunk_me/core/cleanup.py` | Multi-replica horizontal scaling beyond single-container `$0/mo` (`--max-instances=1`). |
| `IMP-18` | Partial `cancelled` `ArenaRun` persistence on abort + async post-stream judge | `src/chunk_me/services/arena/`, `frontend/src/components/center-pane/useArenaStream.ts` | When preserving partial aborted answers or shaving ~1–2s off `done` outweighs state/SSE complexity. |
| `IMP-19` | Per-token JWT revocation (`jti` Redis blocklist) / refresh-token rotation | `src/chunk_me/core/security.py` | Multi-user accounts or [Milestone 17](plan/milestone-17-permission-aware-rag.md) RBAC requiring individual session revocation. |
| `IMP-20` | `asyncpg` binary `COPY` bulk chunk insertion | `src/chunk_me/services/indexing.py` | Document upload limits expanding significantly beyond `10 MB` / 250 pages. |

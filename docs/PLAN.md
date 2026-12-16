# IMPLEMENTATION PLAN: ChunkMe — Master Index & Architecture (Milestones 1–17)

This document is the master index and cross-cutting architecture reference for **ChunkMe**, aligned with [SPEC.md](SPEC.md) and [AGENTS.md](../AGENTS.md). Detailed per-milestone blueprints live under [docs/plan/](plan/).

**Working Rule:** Execute strictly **one Milestone at a time**. At the end of each Milestone, run all quality gates (`ruff`, `mypy --strict`, `pytest`), append an entry to [DEV_LOG.md](DEV_LOG.md), and wait for developer review before starting the next Milestone.

---

## 0. Architecture Overview & Cross-Cutting Contracts

### 0.1 Repository Layout
The Python backend lives at the repository root (matching `pyproject.toml` using `uv_build` and `src/chunk_me/`), and the React SPA lives under `frontend/`:

```text
chunk_me/
├── .env.example
├── .gitignore                    # Secrets, venvs, caches, IDE, Node/ONNX artifacts
├── .python-version               # 3.12
├── AGENTS.md
├── Dockerfile                    # Multi-stage single container (M7)
├── docker-compose.yml            # Postgres+pgvector, Redis, optional --profile observability Langfuse
├── pyproject.toml                # uv_build, ruff, mypy --strict, pytest-asyncio
├── uv.lock
├── alembic.ini
├── alembic/
├── docs/
│   ├── SPEC.md
│   ├── DEV_LOG.md
│   ├── ENGINEERING_CHALLENGES.md
│   ├── PLAN.md                   # Master index & cross-cutting contracts (this file)
│   └── plan/                     # Per-milestone blueprints (milestone-01..17)
├── scripts/
│   └── seed_demo.py              # Pre-seeded read-only demo docs (M4+)
├── src/
│   └── chunk_me/
│       ├── __init__.py
│       ├── main.py               # FastAPI app factory & lifespan
│       ├── core/                 # Config, logging, DB, Redis, JWT auth, rate-limit, budget
│       ├── db/                   # SQLAlchemy 2.0 async models & repositories
│       ├── schemas/              # Pydantic v2 schemas & Discriminated Unions
│       ├── services/             # Parsing, chunking, embeddings, retrieval, reranking, LLM, evals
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
Introduced cleanly via Alembic in Milestone 2 (extended with `arena_runs` in Milestone 5, `documents.custom_instructions` in Milestone 9, `documents.cleaned_raw_text` / `cleaned_page_map` in Milestone 14, and `document_figures` in Milestone 15; Milestones 8, 10, 11, 12, 13, and 16 require zero new database tables):

| Table | Purpose | Key Columns & Indexes |
| :--- | :--- | :--- |
| `documents` | Normalized extracted text & structural metadata for uploaded or seeded files | `id (UUID PK)`, `session_id (str nullable, indexed)`, `is_demo (bool)`, `filename`, `content_type`, `byte_size`, `sha256`, `raw_text (TEXT)`, `cleaned_raw_text (TEXT nullable, M14)`, `page_map (JSONB)`, `cleaned_page_map (JSONB nullable, M14)`, `features (JSONB)`, `profiler_thread_id (str nullable)`, `custom_instructions (TEXT nullable, M9)`, `expires_at (timestamptz nullable)`, `created_at` |
| `document_figures` | Extracted PDF figure thumbnails & cached Vision descriptions (M15) | `id (UUID PK)`, `document_id (FK -> documents CASCADE, indexed)`, `figure_id (str(32))`, `page_number (int)`, `source_type (raster\|vector)`, `image_sha256 (str(64), indexed)`, `media_type`, `image_bytes (BYTEA)`, `width`, `height`, `nearby_caption (TEXT nullable)`, `vision_description (TEXT nullable)`, `vision_model (str nullable)`, `created_at` |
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
| **Milestone 1** | Done | Project Skeleton, Tooling, Auth & Async FastAPI Foundation | [milestone-01-foundation.md](plan/milestone-01-foundation.md) |
| **Milestone 2** | Done | Polymorphic Chunking Engine, DB Schema & Async Ingestion Pipeline | [milestone-02-chunking-ingestion.md](plan/milestone-02-chunking-ingestion.md) |
| **Milestone 3** | Done | Hybrid Search (RRF), Parent-Child Hydration & FlashRank Reranking | [milestone-03-hybrid-retrieval.md](plan/milestone-03-hybrid-retrieval.md) |
| **Milestone 4** | Done | LangGraph Ingestion Profiler Agent (HITL), Demo Seed & Frontend Shell | [milestone-04-profiler-frontend-shell.md](plan/milestone-04-profiler-frontend-shell.md) |
| **Milestone 5** | Done | Dual-Mode Parallel Arena, Multiplexed SSE & Chat UI | [milestone-05-dual-mode-arena.md](plan/milestone-05-dual-mode-arena.md) |
| **Milestone 6** | Done | Observability (Langfuse), Live & Offline Evals & Telemetry UI | [milestone-06-observability-evals.md](plan/milestone-06-observability-evals.md) |
| **Milestone 7** | Done | Production Hardening & $0/mo Single-Container Deployment | [milestone-07-production-deployment.md](plan/milestone-07-production-deployment.md) |
| **Milestone 8** | Done | Retrieval Near-Miss Inspector ("Cutoff Line"), Golden Eval Export & Langfuse Trace Enrichment | [milestone-08-near-miss-eval-export.md](plan/milestone-08-near-miss-eval-export.md) |
| **Milestone 9** | Planned | Document-Level Custom Instructions (General Prompt) | [milestone-09-document-instructions.md](plan/milestone-09-document-instructions.md) |
| **Milestone 10** | Planned | 2D Embedding Space Visualization (Chunk & Query Vector Map) | [milestone-10-vector-map.md](plan/milestone-10-vector-map.md) |
| **Milestone 11** | Done | Synthetic Test Query Generator & Batch Evaluation Suite Runner | [milestone-11-query-gen-batch-runner.md](plan/milestone-11-query-gen-batch-runner.md) |
| **Milestone 12** | Planned | Client-Side Chunk Highlighting in ChunksInspector | [milestone-12-chunk-highlighting.md](plan/milestone-12-chunk-highlighting.md) |
| **Milestone 13** | Done | Profiler Agent Audit, Calibration & Risk-Aware HITL Hardening | [milestone-13-profiler-calibration-hardening.md](plan/milestone-13-profiler-calibration-hardening.md) |
| **Milestone 14** | Planned | Spatial PDF Cleanup (10-Page DBSCAN), Dot-Leader Normalization & Key-Value Table Compression | [milestone-14-spatial-pdf-tables.md](plan/milestone-14-spatial-pdf-tables.md) |
| **Milestone 15** | Planned | PDF Figure Extraction & Cached Multimodal Vision Indexing | [milestone-15-figure-vision-indexing.md](plan/milestone-15-figure-vision-indexing.md) |
| **Milestone 16** | Planned | Configurable Reranker Selection (Lazy LRU ONNX Registry & Table-Aware LLM Listwise Reranker) | [milestone-16-configurable-reranker.md](plan/milestone-16-configurable-reranker.md) |
| **Milestone 17** | Needs Discussion | Permission-Aware RAG (RBAC & Pre-Retrieval Metadata Filtering — high risk / open design decisions) | [milestone-17-permission-aware-rag.md](plan/milestone-17-permission-aware-rag.md) |

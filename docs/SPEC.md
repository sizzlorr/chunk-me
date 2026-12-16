# PROJECT SPECIFICATION: ChunkMe — Adaptive RAG & Model Arena Workbench

> **Status:** Living System Specification (Aligned with Milestones 1–17, [PLAN.md](PLAN.md), and [AGENTS.md](../AGENTS.md))

---

## 1. Mission & Engineering Philosophy

**ChunkMe** is a full-stack AI Engineering workbench designed to make Retrieval-Augmented Generation transparent, measurable, and empirically comparable. Instead of treating chunking, retrieval, reranking, and generation as opaque black boxes, ChunkMe lets developers inspect document anatomy, test contrasting indexing strategies on the same corpus, compare models and retrieval pipelines concurrently in real time, and verify answer quality with live and offline evaluations.

### Core Product Principle: Baseline-First & Configurable Features
- **Clean Default Baseline Always Available:** Any file can always be ingested, indexed, retrieved, and evaluated on clean default settings without hidden pre-processing or forced pipeline transformations.
- **All Enhancements Are Strictly Configurable (Opt-In / Toggleable):** Every ingestion, chunking, retrieval, prompting, or multimodal feature (e.g., PDF cleanup, table compression, contextual prefixes, FlashRank reranking, Parent-Child hydration, custom instructions, figure vision indexing) must be exposed as an explicit configuration parameter (reflected in `config_hash` or per-run Arena settings) so users can isolate and empirically A/B-test its impact against the baseline.

### Engineering & Co-Development Standards
- **Incremental Milestone Delivery:** Built strictly **one milestone at a time**. Every completed milestone passes full linting (`ruff`), strict static type checking (`mypy --strict`, `tsc -b`), automated tests (`pytest`), frontend bundling (`vite build`), and a structured [DEV_LOG.md](DEV_LOG.md) review before moving on.
- **Zero Legacy or Cargo-Cult Wrappers:** Modern Python 3.12+ idioms (Pydantic v2 Discriminated Unions & `model_validator`, SQLAlchemy 2.0 `select()`, LangGraph `StateGraph` + `interrupt()`, `uv`) and strict TypeScript (`strict: true`, schema parity in [frontend/src/api/types.ts](../frontend/src/api/types.ts)).
- **Explicit, Auditable Abstractions:** Untyped third-party packages (`pymupdf4llm`, `flashrank`) are isolated behind thin typed adapters so `src/chunk_me/` never relaxes `mypy --strict`.
- **Living Documentation:** Architectural decisions, trade-offs, and benchmarks live in [DEV_LOG.md](DEV_LOG.md); real-world RAG failure modes and fixes follow the 5-part post-mortem template in [ENGINEERING_CHALLENGES.md](ENGINEERING_CHALLENGES.md).

---

## 2. Architecture & Locked-In Stack

| Layer | Specification & Guardrails |
| :--- | :--- |
| **Backend API** | Python 3.12+, FastAPI (factory pattern + lifespan), Uvicorn, Pydantic v2, `pydantic-settings`, `structlog`, `PyJWT` (signed Bearer JWT), `tenacity` |
| **Package & Quality Tooling** | `uv` exclusively (no `pip`), `ruff` (lint + format), `mypy --strict`, `pytest`, `pytest-asyncio`, `httpx` |
| **Database & Cache** | PostgreSQL 16 + `pgvector` (`SQLAlchemy 2.0 async` + `asyncpg` + `Alembic`, `pool_pre_ping=True`, `pool_recycle`, Neon SSL ready) and Redis (`redis.asyncio`, Upstash `rediss://` TLS ready) |
| **Document Storage & Parsing** | `pymupdf` / `pymupdf4llm` (digital PDFs with `PageSpan` offsets), UTF-8 `.md` and `.txt` up to `10 MB`; normalized text & structural metadata stored directly in PostgreSQL (no S3/MinIO or persistent local upload dirs) |
| **LLM Gateway (`LLMProvider`)** | Custom typed protocol combining **Google Gemini** (`google-genai`) and **OpenRouter** (`openai.AsyncOpenAI`, strict `json_schema` mode + 1-shot validation repair retry). No `litellm`. |
| **Embeddings** | Dual selectable **768-dim** providers: Gemini (`gemini-embedding-001` via MRL + retrieval task types) and OpenRouter (`openai/text-embedding-3-small`), backed by per-batch Redis caching and quota-aware 429 retry/resume |
| **Local Reranking** | Local ONNX Cross-Encoder (`flashrank` / `ms-marco-MiniLM-L-12-v2`) executed via `asyncio.to_thread(...)` and pre-baked into the Docker image (no `torch` or `sentence-transformers`) |
| **Agents & Workflows** | LangGraph `StateGraph` (`extract_features -> recommend_config -> interrupt(approval) -> enqueue_indexing_job`) persisted via `AsyncPostgresSaver` (`psycopg` checkpoint pool with Neon pre-ping & keepalives) |
| **Observability & Evals** | Langfuse Cloud default (`--profile observability` local self-hosted option in `docker-compose.yml`) with typed no-op fallback; decoupled single-side live `LLM-as-a-Judge` + programmatic `[n]` citation audit; offline `DeepEval` golden suite (`--dev` only, `@pytest.mark.eval`) |
| **Frontend (`frontend/`)** | Vite + React 19 + TypeScript (`strict: true`) + Tailwind CSS v4 + Lucide Icons + `react-markdown` / `remark-gfm`; native `fetch()` + `ReadableStream` SSE client with `AbortController` |
| **Deployment (`$0/mo`)** | Single multi-stage `Dockerfile` serving built React SPA + FastAPI + pre-baked FlashRank ONNX weights on `${PORT:-8080}`, targeting **Google Cloud Run** (1 GiB RAM, scale-to-zero) or Render + Neon Postgres + Upstash Redis ([DEPLOYMENT.md](DEPLOYMENT.md)) |

---

## 3. Core Product Capabilities

### 3.1 Access Control, Demo Seed & Session Isolation
- **Passcode-Gated Bearer JWT Auth:** Separate `demo` and `admin` roles issued by `POST /api/v1/auth/login` with signed `Authorization: Bearer <token>` headers (no cookies, optional iframe compatibility via `ALLOW_IFRAME_EMBEDDING`).
- **Isolated Workspaces & Auto-Cleanup:** Queries scope strictly to `is_demo=True OR session_id == current_session.session_id`. Pre-seeded read-only demo documents are ready immediately; non-demo guest uploads expire cleanly on a 24h TTL while admin uploads persist.

### 3.2 Calibrated LangGraph Profiler Agent (HITL)
- **5-Zone Stratified Structural Analysis:** Samples early (`10%`), early-mid (`30%`), middle (`50%`), late-mid (`70%`), and appendix (`90%`) bands plus the densest code/table hotspot (`code_hotspot`), tracking unfenced PDF code runs (`max_code_block_tokens`, `late_code_ratio`, `paragraph_token_p95`).
- **Guarded Recommendations & Calibration:** Prevents uncapped `Semantic` chunks on multi-page code/table manuals, exposes 1-click `alternative_config` switching, surfaces risk/quota warnings, and enforces rubric-based confidence ceilings (`high`, `medium`, `low`) with Langfuse usage/cost logging.

### 3.3 Polymorphic Chunking & Incremental Indexing
- **4 Strategy Variants (Canonical `config_hash`):** `recursive`, `parent_child` (with configurable `parent_overlap` & child-vs-parent retrieval), `semantic` (adaptive probe windowing on large PDFs), and `markdown` (hierarchy breadcrumbs without orphan headers), all supporting `contextual_prefix` and `embedding_provider` selection.
- **Multi-Strategy & Fault-Tolerant Jobs:** Add multiple strategies per document without re-running the Profiler; failed jobs retain completed Redis embedding batches and resume cleanly on **Retry**.

### 3.4 Hybrid Search, Reranking & Cutoff Inspector
- **PostgreSQL RRF + Relaxed-OR Sparse Fallback:** Fuses `pgvector` partial HNSW cosine similarity and `tsvector` GIN full-text search via Reciprocal Rank Fusion (`rrf_k`, `fts_mode`), automatically widening verbose natural-language queries when strict FTS returns sparse hits.
- **Hydration & Near-Miss Cutoff:** Off-thread FlashRank cross-encoder scoring (`child` or `parent` target), Parent-Child hydration, configurable `max_context_tokens` budget, and full visibility into **Near-Miss Cutoff** candidates (`rerank_cutoff`, `rrf_cutoff`, `token_budget`).

### 3.5 3-Mode Parallel Arena, Batch Suite & Synthetic Questions
- **Comparison Modes & Presets:** **Model A vs B** (shared retrieval), **Strategy A vs B** (two parallel retrievals), and **Pipeline Ablation** (shared model & index, divergent retrieval/generation settings), plus 1-click experiment presets (`Hybrid vs Dense`, `FlashRank ON vs OFF`, `Hydration ON vs OFF`, `Strict vs Free Citations`).
- **Multiplexed SSE & Citations:** Concurrent streaming via `asyncio.TaskGroup` (`run_started`, `retrieval`, `delta`, `metrics`, `streams_done`, `eval_result`, `error`), live TTFT/latency/tokens/USD spend, clickable inline `[n]` citation previews synced with `ChunksInspector`, single-side Retry, Rerun, Delete, and **Open in Langfuse**.
- **On-Demand Synthetic Question Generator & Batch Runner:** Generates 5 categorized questions (`fact_lookup`, `multi_chunk_synthesis`, `tail_retrieval`, `comparison`, `abstention_probe`) cached 24h in Redis; **Batch Runner** executes 1–10 queued or imported `.json` eval cases sequentially with `0s/3s/6s` pacing, Pause/Resume/Skip/Stop, HTTP 429/budget auto-pause, `Run AI Judge: Off` latency-only toggle, and a session-pinned **Batch Summary Scorecard** (`Expected Facts %`, Markdown/JSON export).

### 3.6 Live & Offline Evals + Langfuse Observability
- **Decoupled Parallel LLM-as-a-Judge:** Evaluates Side A and Side B independently in parallel using evidence-first schema ordering (`abstention`, `unsupported_claims`, `missing_details`, `notes` before numeric scores) plus programmatic `[n]` citation auditing and sanitized `fallback_reason` surfacing.
- **Golden Eval Export & DeepEval:** Export any Arena trial to a `DeepEval`-compatible JSON test case and verify against `tests/evals/golden_dataset.json` via `uv run pytest tests/evals --run-evals`.

---

## 4. Security, Isolation & Performance Invariants

1. **Auth & Embedding Safety:** Strict Bearer JWT auth (`Authorization: Bearer <token>`), zero cookie reliance, and configurable iframe compatibility (`ALLOW_IFRAME_EMBEDDING`).
2. **Row-Level Tenant Scoping:** All document, index, retrieval, and Arena queries filter on `is_demo=True OR session_id == current_session.session_id`; mutations/deletes on `is_demo=True` documents are blocked.
3. **Async Discipline:** CPU/blocking tasks (PDF parsing, FlashRank ONNX inference) always run inside `asyncio.to_thread(...)`. External LLM and embedding calls are bounded by `asyncio.Semaphore`.
4. **Error Isolation & Cost Controls:** `asyncio.TaskGroup` Arena streaming catches provider errors per side so a failure on Side A never cancels Side B; Redis sliding-window rate limits and an atomic daily USD budget circuit breaker protect shared API keys.

---

## 5. Milestone Status & Roadmap (Milestones 1–17)

| Milestone | Status | Scope | Blueprint |
| :--- | :--- | :--- | :--- |
| **M1** | Done | Project Skeleton, Auth, Rate Limiting & SSE Demo Foundation | [milestone-01-foundation.md](plan/milestone-01-foundation.md) |
| **M2** | Done | Polymorphic Chunking Engine, DB Schema & Async Ingestion Pipeline | [milestone-02-chunking-ingestion.md](plan/milestone-02-chunking-ingestion.md) |
| **M3** | Done | Hybrid Search (RRF), Parent-Child Hydration & FlashRank Reranking | [milestone-03-hybrid-retrieval.md](plan/milestone-03-hybrid-retrieval.md) |
| **M4** | Done | LangGraph Ingestion Profiler Agent (HITL), Demo Seed & Frontend Shell | [milestone-04-profiler-frontend-shell.md](plan/milestone-04-profiler-frontend-shell.md) |
| **M5** | Done | Dual-Mode Parallel Arena, Multiplexed SSE & Chat UI | [milestone-05-dual-mode-arena.md](plan/milestone-05-dual-mode-arena.md) |
| **M6** | Done | Observability (Langfuse), Live & Offline Evals & Telemetry UI | [milestone-06-observability-evals.md](plan/milestone-06-observability-evals.md) |
| **M7** | Done | Production Hardening & $0/mo Single-Container Deployment | [milestone-07-production-deployment.md](plan/milestone-07-production-deployment.md) |
| **M8** | Done | Near-Miss Cutoff Inspector, Golden Eval Export & Langfuse Trace Enrichment | [milestone-08-near-miss-eval-export.md](plan/milestone-08-near-miss-eval-export.md) |
| **M9** | Planned | Document-Level Custom Instructions & Prompt A/B Overrides | [milestone-09-document-instructions.md](plan/milestone-09-document-instructions.md) |
| **M10** | Planned | 2D Embedding Space Visualization (Chunk & Query Vector Map) | [milestone-10-vector-map.md](plan/milestone-10-vector-map.md) |
| **M11** | Done | Synthetic Test Query Generator & Batch Evaluation Suite Runner | [milestone-11-query-gen-batch-runner.md](plan/milestone-11-query-gen-batch-runner.md) |
| **M12** | Planned | Client-Side Chunk Highlighting in ChunksInspector | [milestone-12-chunk-highlighting.md](plan/milestone-12-chunk-highlighting.md) |
| **M13** | Done | Profiler Agent Audit, Calibration & Risk-Aware HITL Hardening | [milestone-13-profiler-calibration-hardening.md](plan/milestone-13-profiler-calibration-hardening.md) |
| **M14** | Planned | Spatial PDF Cleanup (10-Page DBSCAN), Dot-Leader Normalization & Key-Value Table Compression | [milestone-14-spatial-pdf-tables.md](plan/milestone-14-spatial-pdf-tables.md) |
| **M15** | Planned | PDF Figure Extraction & Cached Multimodal Vision Indexing | [milestone-15-figure-vision-indexing.md](plan/milestone-15-figure-vision-indexing.md) |
| **M16** | Planned | Configurable Reranker Selection (Lazy LRU ONNX Registry & Table-Aware LLM Listwise Reranker) | [milestone-16-configurable-reranker.md](plan/milestone-16-configurable-reranker.md) |
| **M17** | Needs Discussion | Permission-Aware RAG (RBAC & Pre-Retrieval Metadata Filtering — high risk / open design decisions) | [milestone-17-permission-aware-rag.md](plan/milestone-17-permission-aware-rag.md) |

For full database schemas, API contracts, and architectural gotchas, see [PLAN.md](PLAN.md).

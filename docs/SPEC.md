# PROJECT SPECIFICATION: ChunkMe — Adaptive RAG & Model Arena Workbench

> **Status:** Living System Specification (Aligned with Milestones 1–26, [PLAN.md](PLAN.md), and [AGENTS.md](../AGENTS.md))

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
| **Database & Cache** | PostgreSQL 16 + `pgvector` (`SQLAlchemy 2.0 async` + `asyncpg` + `Alembic`, including `0009` index hygiene and `documents.has_cleaned_text` generated flag (M24), `pool_pre_ping=True`, `pool_recycle`, Neon SSL ready) and Redis (`redis.asyncio`, Upstash `rediss://` TLS ready) |
| **Document Storage & Parsing** | `pymupdf` / `pymupdf4llm` (digital PDFs with `PageSpan` offsets, optional dual raw and spatially cleaned `cleaned_raw_text` / `cleaned_page_map` via pure-NumPy 10-page DBSCAN, and offline raster/vector figure thumbnail extraction persisted in `document_figures` at `$0` LLM cost), UTF-8 `.md` and `.txt` up to `10 MB`; normalized text, figures & structural metadata stored directly in PostgreSQL (no S3/MinIO or persistent local upload dirs) |
| **LLM Gateway (`LLMProvider`)** | Custom typed protocol combining **Google Gemini** (`google-genai`) and **OpenRouter** (`openai.AsyncOpenAI`, strict `json_schema` mode + 1-shot validation repair retry). No `litellm`. Also powers lazy Vision AI figure captioning (`vision_primary_model` Gemini + `vision_fallback_model` OpenRouter, cached by image SHA-256 across Redis & PostgreSQL). |
| **Embeddings & Projection** | Dual selectable **768-dim** providers: Gemini (`gemini-embedding-001` via MRL + retrieval task types) and OpenRouter (`openai/text-embedding-3-small`), backed by per-batch Redis caching and quota-aware 429 retry/resume; pure-`numpy` powers both 10-page DBSCAN spatial PDF cleanup and 2D SVD PCA embedding projection |
| **Reranking** | Lazy LRU ONNX `RerankerRegistry` (`flashrank` / `ms-marco-MiniLM-L-12-v2` pre-baked default + curated ONNX models executed via `asyncio.to_thread(...)`, no `torch` or `sentence-transformers`) plus optional table-aware `LLMListwiseReranker` (`llm_listwise`, `llm_reranker_model`) |
| **Agents & Workflows** | LangGraph `StateGraph` (`extract_features -> recommend_config -> interrupt(approval) -> enqueue_indexing_job`) persisted via `AsyncPostgresSaver` (`psycopg` checkpoint pool with Neon pre-ping & keepalives) |
| **Observability & Evals** | Langfuse Cloud default (`--profile observability` local self-hosted option in `docker-compose.yml`) with typed no-op fallback; decoupled single-side live `LLM-as-a-Judge` + programmatic `[n]` citation audit; offline `DeepEval` golden suite (`--dev` only, `@pytest.mark.eval`); CLI harness `scripts/rag_bench.py` (`src/chunk_me/bench/`) |
| **Frontend (`frontend/`)** | Vite + React 19 + TypeScript (`strict: true`) + Tailwind CSS v4 + Lucide Icons + `react-markdown` / `remark-gfm` (with `skipHtml`, URL protocol allowlist, and blocked external `<img>` beacons); Charcoal Dark single-theme compact workbench UI (M23) with floating sidebars, popup-button `SectionModal` inspectors, open Arena canvas, and preserved Workbench state across `/results` navigation; interactive SVG 2D PCA `VectorMap` (with fullscreen zoom/pan modal) and `/results` / `/results/{id}` analytics charts; native `fetch()` + `ReadableStream` SSE client with `AbortController` |
| **Deployment (`$0/mo`)** | Single multi-stage `Dockerfile` serving built React SPA + FastAPI + pre-baked FlashRank ONNX weights on `${PORT:-8080}`, targeting **Google Cloud Run** (1 GiB RAM, scale-to-zero) or Render + Neon Postgres + Upstash Redis ([DEPLOYMENT.md](DEPLOYMENT.md)) |

---

## 3. Core Product Capabilities

### 3.1 Access Control, Demo Seed & Session Isolation
- **Passcode-Gated Bearer JWT Auth:** Separate `demo` and `admin` roles issued by `POST /api/v1/auth/login` with signed `Authorization: Bearer <token>` headers (no cookies, optional iframe compatibility via `ALLOW_IFRAME_EMBEDDING`).
- **Isolated Workspaces & Auto-Cleanup:** Queries scope strictly to `is_demo=True OR session_id == current_session.session_id`. Pre-seeded read-only demo documents are ready immediately; non-demo guest uploads expire cleanly on a 24h TTL while admin uploads persist. `SessionCleanupWorker` also purges orphaned LangGraph checkpoints (M24) and decouples `SESSION_CLEANUP_INTERVAL_SECONDS` (default `21600`, 6h) from `STALE_INDEX_TIMEOUT_SECONDS` (default `900`) so Neon compute stays suspended when idle.

### 3.2 Calibrated LangGraph Profiler Agent (HITL)
- **5-Zone Stratified Structural Analysis:** Samples early (`10%`), early-mid (`30%`), middle (`50%`), late-mid (`70%`), and appendix (`90%`) bands plus the densest code/table hotspot (`code_hotspot`), tracking unfenced PDF code runs (`max_code_block_tokens`, `late_code_ratio`, `paragraph_token_p95`).
- **Guarded Recommendations & Calibration:** Prevents uncapped `Semantic` chunks on multi-page code/table manuals, exposes 1-click `alternative_config` switching, surfaces risk/quota warnings, and enforces rubric-based confidence ceilings (`high`, `medium`, `low`) with Langfuse usage/cost logging.

### 3.3 Polymorphic Chunking, Preprocessing, Vision Indexing & Saved Presets
- **4 Strategy Variants (Canonical `config_hash`):** `recursive`, `parent_child` (with configurable `parent_overlap` & child-vs-parent retrieval), `semantic` (adaptive probe windowing on large PDFs), and `markdown` (hierarchy breadcrumbs without orphan headers), all supporting `contextual_prefix`, `embedding_provider`, opt-in M14 preprocessing flags (`strip_headers_footers`, `normalize_dot_leaders`, and `table_format="key_value"` with cross-page table stitching, two-row header flattening, row-bounded KV splitting, validation fallback `RejectedTableFallback` retaining malformed tables as raw Markdown, and preserved `raw_table_markdown`), and opt-in M15 `include_figures` (lazy Vision AI captioning cached by image SHA-256 across Redis & PostgreSQL, figure-tagged chunks, and clickable previews in `ChunksInspector`).
- **Multi-Strategy, Naming, Presets & Fault-Tolerant Jobs:** Add multiple strategies per document without re-running the Profiler; rename indexes (`PATCH /api/v1/indexes/{id}`); save and manage reusable document-agnostic `chunking` and `pipeline` presets via `ConfigPreset` CRUD (`/api/v1/presets`, private per-session + admin public); failed jobs retain completed Redis embedding batches and resume cleanly on **Retry**.

### 3.4 Hybrid Search, Reranking & Cutoff Inspector
- **PostgreSQL RRF + Relaxed-OR Sparse Fallback:** Fuses `pgvector` partial HNSW cosine similarity (with `SET LOCAL hnsw.iterative_scan = relaxed_order` for filtered recall) and partial `tsvector` GIN full-text search (`WHERE embedding IS NOT NULL`) via Reciprocal Rank Fusion (`rrf_k`, `fts_mode`), automatically widening verbose natural-language queries when strict FTS returns sparse hits.
- **Hydration, Configurable Reranking & Near-Miss Cutoff:** Off-thread FlashRank ONNX registry (`reranker_model` supporting curated ONNX models or table-aware `llm_listwise` with selectable `llm_reranker_model`), Parent-Child hydration (`child` or `parent` rerank target, `parent_score_aggregation`: `max` / `sum` / `rrf_bonus`), configurable `max_context_tokens` budget, and full visibility into **Near-Miss Cutoff** candidates (`rerank_cutoff`, `rrf_cutoff`, `token_budget`).

### 3.5 3-Mode Parallel Arena, Custom Instructions, Batch Suite & Synthetic Questions
- **Comparison Modes, Drawer Actions & Saved Presets:** **Model A vs B** (shared retrieval), **Strategy A vs B** (two parallel retrievals), and **Pipeline Ablation** (shared model & index, divergent retrieval/generation/prompt settings), configured inside the `Configure A / B` drawer with quick utilities (`Clean Baseline`, `Reset Defaults`, `Copy A → B`, `Swap A ↔ B`) and reusable saved `ConfigPreset` CRUD (`/api/v1/presets`).
- **Document-Level Custom Instructions (`M9`):** Persist domain and formatting rules per document (`PATCH /api/v1/documents/{id}/instructions`), toggle them quickly in Arena via `Doc Rules`, test per-side **`Prompt A vs B`** overrides in Pipeline Ablation mode, and filter session benchmarks by `All / Baseline / Prompted`.
- **Multiplexed SSE & Citations:** Concurrent streaming via `asyncio.TaskGroup` (`run_started`, `retrieval`, `delta`, `metrics`, `streams_done`, `eval_result`, `error`), live TTFT/latency/tokens/USD spend, clickable inline `[n]` citation previews synced with `ChunksInspector`, collapsible batch group containers, setup-change/session dividers, verdict accent strips, single-side Retry, Rerun, Delete, and **Open in Langfuse**.
- **On-Demand Synthetic Question Generator & Batch Runner:** Generates 5 categorized questions (`fact_lookup`, `multi_chunk_synthesis`, `tail_retrieval`, `comparison`, `abstention_probe`) cached 24h in Redis; **Batch Runner** executes 1–10 queued or imported `.json` eval cases sequentially with `0s/3s/6s` pacing, Pause/Resume/Skip/Stop, HTTP 429/budget auto-pause, `Run AI Judge: Off` latency-only toggle, `expect_abstention` probe tagging (auto-applied on `abstention_probe` suggestions, toggleable per query or via JSON import), a session-pinned **Batch Summary Scorecard** splitting Answerable verdicts from Abstention Pass Rate (`Expected Facts %`, Markdown/JSON export), and **Save / Publish Benchmark Report** to `/api/v1/results`.

### 3.6 Live & Offline Evals + Langfuse Observability
- **Decoupled Parallel LLM-as-a-Judge:** Evaluates Side A and Side B independently in parallel using evidence-first schema ordering (`abstention`, `unsupported_claims`, `missing_details`, `instruction_violations`, `notes` before numeric scores; factual grounding takes precedence over conflicting document instructions) across three rubrics (`standard`, `no_citations`, and `abstention` — where two faithful refusals always tie and hallucinations are penalized, recorded via `SideEvalScore.abstained`) plus programmatic `[n]` citation auditing and sanitized `fallback_reason` surfacing.
- **Golden Eval Export & DeepEval:** Export any Arena trial to a `DeepEval`-compatible JSON test case and verify against `tests/evals/golden_dataset.json` via `uv run pytest tests/evals --run-evals`.

### 3.7 2D Embedding Space Vector Map (`M10`)
- **Pure-NumPy SVD PCA Projection:** `GET /api/v1/documents/{document_id}/indexes/{index_id}/projection` projects an index's 768-dim chunk embeddings into normalized 2D coordinates off-thread (`asyncio.to_thread`), cached in Redis per index and evicted on index retry or document/index deletion.
- **Query Projection & Retrieval Overlays:** Optionally projects the active Arena query into the same PCA basis (returning a graceful `query_warning` if query embedding fails), highlights Top-K and Near-Miss chunks (matching both `source_chunk_id` and hydrated parent `chunk_id`), supports Side A/B switching, and renders inside an interactive SVG scatter plot with a fullscreen zoom/pan modal.

### 3.8 Persisted Benchmark Reports & CLI Experiment Runner (`M18` & `M19`)
- **Persisted Reports (`/api/v1/results` & `/results/{id}`):** Stores self-contained benchmark snapshots (`benchmark_reports`: runs, retrieval telemetry, near-miss chunks, judge verdicts, failure taxonomy, and Markdown conclusions) supporting UUID or readable slug lookup, admin public publishing, local-dev admin **Publish to Prod** (`GET /api/v1/admin/prod-publish-config`, `POST /api/v1/results/{id_or_slug}/publish-to-prod`) pushing local Benchmark Reports to `PUBLIC_BASE_URL` with optional slug overwrite, and 30-day private report TTL cleanup. `/results` hosts the public/saved reports directory; `/results/{id}` renders dynamic analytics (Conclusions Markdown, 5-bucket Failure Taxonomy, Stage Latency Breakdown, Quality-vs-Cost Pareto, Query Suite Heatmap, CSV export, and expandable chunk/near-miss drill-down).
- **CLI RAG Benchmark Runner (`scripts/rag_bench.py`):** Deterministic HTTP/SSE harness (`src/chunk_me/bench/`) driving reproducible `experiments/<date>-<slug>/` runs (`validate`, `dry-run`, `suggest-questions`, `retrieve`, resumable `--max-usd`-capped `run`, offline `analyze`, and `publish`), paired with `.agents/skills/rag-design` and `.agents/skills/rag-run`.

---

## 4. Security, Isolation & Performance Invariants

1. **Auth, Origin & Transport Safety:** Strict Bearer JWT auth (`Authorization: Bearer <token>`), zero cookie reliance, configurable iframe compatibility (`ALLOW_IFRAME_EMBEDDING`), production `ADMIN_PASSCODE` minimum length (`>= 12`), shorter `admin` JWT TTL (`ADMIN_JWT_TTL_HOURS`), defense-in-depth HTTP headers (`Content-Security-Policy` with conditional `frame-ancestors`, `Permissions-Policy`, production `Strict-Transport-Security`), and pinned `PUBLIC_BASE_URL` / `ALLOWED_PUBLIC_HOSTS` origin resolution.
2. **Row-Level Tenant Scoping:** All document, index, retrieval, and Arena queries filter on `is_demo=True OR session_id == current_session.session_id`; mutations/deletes on `is_demo=True` documents are blocked.
3. **Async Discipline:** CPU/blocking tasks (PDF parsing, FlashRank ONNX inference) always run inside `asyncio.to_thread(...)`. External LLM and embedding calls are bounded by `asyncio.Semaphore`.
4. **Error Isolation & Cost Controls:** `asyncio.TaskGroup` Arena streaming catches provider errors per side so a failure on Side A never cancels Side B; Redis sliding-window rate limits and an atomic daily USD budget circuit breaker protect shared API keys.
5. **Prompt & Rendering Safety + Health Isolation:** `<untrusted_context>` / `<untrusted_response>` delimiters isolate untrusted document/model content across all LLM prompts; frontend `ReactMarkdown` enforces `skipHtml`, strict URL protocol allowlists, and external `<img>` beacon blocking; `/results` enforces a `10 MB` client-side JSON upload cap; `/api/v1/health` caches probes (`HEALTH_CACHE_TTL_SECONDS`) and sanitizes errors in production alongside dependency-free `/livez` liveness probes.

---

## 5. Milestone Status & Roadmap

See [PLAN.md](PLAN.md#1-milestone-index) as the single source of truth for milestone status, PostgreSQL schema summaries, API contracts, and upcoming milestone blueprints (`M12`, `M21`, and exploratory `M17`), and [DEV_LOG.md](DEV_LOG.md) for shipped milestone implementation logs.

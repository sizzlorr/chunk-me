<div align="center">

# ChunkMe — Adaptive RAG & Model Arena Workbench

**Inspect, benchmark, and debug every stage of Retrieval-Augmented Generation — from PDF structure profiling, spatial cleanup, and figure vision indexing to polymorphic chunking, Hybrid RRF + configurable reranking, side-by-side LLM streaming, live LLM-as-a-Judge evals, 2D vector maps, persisted `/results/{id}` reports, CLI benchmarking, and full Langfuse observability.**

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688?style=flat-square&logo=fastapi&logoColor=white)](src/chunk_me/main.py)
[![React 19 + TS](https://img.shields.io/badge/React_19-TypeScript_Strict-61DAFB?style=flat-square&logo=react&logoColor=black)](frontend/package.json)
[![PostgreSQL + pgvector](https://img.shields.io/badge/PostgreSQL-pgvector_HNSW_%2B_FTS-4169E1?style=flat-square&logo=postgresql&logoColor=white)](src/chunk_me/services/retrieval/service.py)
[![LangGraph](https://img.shields.io/badge/LangGraph-HITL_Profiler-1C3C3C?style=flat-square)](src/chunk_me/agents/profiler.py)
[![FlashRank ONNX](https://img.shields.io/badge/FlashRank-Local_ONNX_%2B_LLM_Rerank-FF6F00?style=flat-square)](src/chunk_me/services/reranker.py)
[![Langfuse](https://img.shields.io/badge/Langfuse-Tracing_%26_Scores-000000?style=flat-square)](src/chunk_me/observability/langfuse_client.py)
[![Deploy $0/mo](https://img.shields.io/badge/Docker-Cloud_Run_%2F_Render-099CEC?style=flat-square&logo=docker&logoColor=white)](Dockerfile)

</div>

---

ChunkMe is an end-to-end **AI Engineering Workbench** built for engineers who want proof—not guesswork—about why a RAG pipeline succeeds or hallucinates. Upload a technical PDF, Markdown, or text file (or jump straight into pre-indexed demo workspaces), let the Human-in-the-Loop LangGraph Profiler analyze its structure, index multiple chunking strategies side-by-side (with opt-in spatial cleanup, table compression, figure vision indexing, and custom instructions), inspect chunks in a 2D embedding space vector map, run controlled A/B comparisons or reproducible CLI benchmark suites, and publish persisted analytics reports to `/results/{id}` with citation audits, near-miss cutoff telemetry, and trace links into Langfuse.

---

## What This Beast Is Capable Of

### 1. Calibrated Human-in-the-Loop Ingestion Profiler (`LangGraph`)
- **5-Zone Stratified Document Analysis:** Samples early (`10%`), early-mid (`30%`), middle (`50%`), late-mid (`70%`), and appendix (`90%`) bands plus the densest code/table hotspot — detecting multi-page Python/C/PIO code listings even without Markdown fences (`late_code_ratio`, `max_code_block_tokens`, `paragraph_token_p95`).
- **PostgreSQL-Checkpointed Approval (`interrupt()`):** Pauses between recommendation and indexing via `AsyncPostgresSaver` (`psycopg`) so you can inspect the reasoning, toggle a **1-click alternative strategy**, or customize any parameter before embedding begins.
- **Calibrated Confidence & Risk Guardrails:** Replaces naive LLM confidence with deterministic rubric tiers (`High`, `Medium`, `Low`), transparent `calibration_factors`, bounded `Semantic` `max_chunk_size` ceilings on code/table-heavy manuals, and actionable quota/trade-off warnings.

### 2. Polymorphic Chunking, Preprocessing, Vision Indexing & Saved Presets
- **4 Strategy Variants (Pydantic v2 Discriminated Union):**
  - `Recursive` — Token-bounded splitting with customizable separator hierarchy.
  - `Parent-Child` — Embed & search crisp child snippets (`child_chunk_size`) while optionally hydrating full parent passages (`parent_chunk_size`, `parent_overlap`) for LLM context.
  - `Semantic Breakpoints` — Embedding-similarity boundary splitting with adaptive probe windowing on large PDFs to reduce API calls.
  - `Markdown Header` — Hierarchy-aware ATX header splitting (`#`–`######`) with breadcrumb preservation and zero orphan header-only chunks.
- **Dual Embedding Providers (768 dims) & Incremental Resume:** Choose **Google Gemini** (`gemini-embedding-001`) or **OpenRouter** (`openai/text-embedding-3-small`) per strategy, backed by **per-batch Redis vector caching** and `retryDelay`-aware HTTP 429 handling so failed jobs resume from cached batches on **Retry**.
- **Opt-In PDF Preprocessing (`M14`):** All disabled by default to preserve clean baselines and reflected in `config_hash` when enabled:
  - `strip_headers_footers` — Pure-NumPy 10-page DBSCAN spatial cleanup removing repeating PDF margin headers/footers.
  - `normalize_dot_leaders` — Collapses PDF dot-leader runs into compact `" | "` delimiters at index time.
  - `table_format="key_value"` — Cross-page Markdown table stitching, two-row header flattening, row-bounded KV splitting, and automatic validation fallback retaining malformed tables as raw Markdown (`raw_table_markdown` preserved in metadata).
- **Opt-In PDF Figure Extraction & Vision AI Indexing (`M15`):** Extracts raster and vector diagram thumbnails offline during PDF upload (`$0` LLM cost, stored in `document_figures`). When `include_figures=true`, lazily captions figures via Gemini primary + OpenRouter fallback, caches captions by image SHA-256 across Redis & PostgreSQL, tags chunks, and renders clickable figure thumbnail previews inside `ChunksInspector`.
- **Optional `[Document | Section]` Contextual Prefix**, canonical deduplication by `(document_id, config_hash)`, **custom strategy display names** (`PATCH /api/v1/indexes/{id}`), and reusable **Chunking & Pipeline Config Presets CRUD** (`/api/v1/presets`, private per-session + admin public).

### 3. Hybrid Search, Configurable Reranker Registry & Near-Miss Cutoff Inspector
- **Single-Query PostgreSQL RRF Engine:** Combines **Dense Vector** (`pgvector` partial HNSW cosine similarity with `hnsw.iterative_scan = relaxed_order`) and **Sparse BM25/FTS** (partial `tsvector` GIN with `WHERE embedding IS NOT NULL`, configurable `fts_mode` relaxed-OR fallback, and optional `fts_length_norm`) via **Reciprocal Rank Fusion (RRF)** (`rrf_k`, `dense_weight`, `sparse_weight`).
- **Configurable Reranker Registry (`M16`):** Choose between 4 curated local **FlashRank ONNX** cross-encoders (`ms-marco-MiniLM-L-12-v2` pre-baked default, `ms-marco-TinyBERT-L-2-v2`, `ce-esci-MiniLM-L12-v2`, `ms-marco-MultiBERT-L-12`) loaded lazily in a thread-safe LRU cache via `asyncio.to_thread(...)` (zero PyTorch bloat), or the table-aware **LLM Listwise Reranker** (`llm_listwise` with selectable catalog `llm_reranker_model` and up to 1,500-token passages).
- **Parent-Child Hydration & Aggregation:** Supports `child` or `parent` rerank targets plus `parent_score_aggregation` (`max`, `sum`, `rrf_bonus`) to reward multi-child parent matches.
- **Near-Miss "Cutoff Line" Visibility:** Every retrieval snapshot separates **Selected Top-K Chunks** from excluded runner-ups (`rerank_cutoff`, `rrf_cutoff`, `token_budget`), recording exact rank shifts, RRF/rerank scores, and token counts in both the UI and Langfuse.

### 4. 3-Mode Side-by-Side Arena & Document Custom Instructions
- **10 Curated Models Across Gemini & OpenRouter:**
  - **Google Gemini (3):** `gemini-3.5-flash-lite`, `gemini-3.5-flash`, `gemini-3.8-flash`
  - **OpenRouter (7):** `anthropic/claude-haiku-5.5`, `openai/gpt-4.1-mini`, `openai/gpt-5-mini`, `deepseek/deepseek-v4.1-flash`, `deepseek/deepseek-v3.2`, `qwen/qwen3.7-flash`, `z-ai/glm-5.3-flash`
- **`Configure A / B` Drawer & Reusable Saved Presets:** Toggle `Model A vs B`, `Strategy A vs B`, or `Pipeline Ablation` with quick utilities (`Clean Baseline`, `Reset Defaults`, `Copy A → B`, `Swap A ↔ B`) and reusable saved `ConfigPreset` CRUD (`/api/v1/presets`). Full pipeline knobs include `Top-K`, `Max Context Tokens`, `Context Order` (`Relevance`, `Doc Order`, `Lost-in-Middle`), `Strict vs Free Citations`, `Metadata Headers`, `Temperature`, `Max Tokens`, `RRF K`, `FTS Mode`, `Reranker Model`, `Parent Score Aggregation`, and candidate pool sizing. See [**docs/RAG_CONFIG_SPEC.md**](docs/RAG_CONFIG_SPEC.md) for every tunable field, range, and default.
- **Document-Level Custom Instructions (`M9`):** Attach persistent domain rules and formatting constraints per document (`PATCH /api/v1/documents/{id}/instructions`), toggle them quickly via `Doc Rules`, compare per-side **`Prompt A vs B`** overrides in Pipeline Ablation mode, and filter session benchmarks by `All / Baseline / Prompted`.
- **True Parallel Multiplexed SSE (`asyncio.TaskGroup`):** Streams Side A and Side B concurrently over one `POST` `ReadableStream` with **per-side error isolation**, live **TTFT**, total latency, token counts, USD cost, clickable inline `[n]` citation highlighting, collapsible **Batch Group containers**, setup-change/session dividers, verdict accent strips, and single-side **Retry**.

### 5. Live LLM-as-a-Judge, Batch Suite, Persisted `/results` Analytics & CLI Bench Runner
- **Decoupled Evidence-First Judge (Answerable + Abstention + Instructions):** Evaluates Side A and Side B independently in parallel (`_SingleSideJudgeOutput`: `abstention`, `unsupported_claims`, `missing_details`, `instruction_violations`, `notes` before numeric scores) across `standard`, `no_citations`, and `abstention` rubrics (where two faithful refusals tie at `Abstention Accuracy = 1.0` and hallucinations are penalized), plus programmatic `[n]` citation auditing, OpenRouter strict `json_schema` mode + 1-shot validation repair retry, and `Run AI Judge: Off` for latency-only runs.
- **On-Demand Synthetic Question Generator & Sequential Batch Runner:** Generates 5 stratified probes (`fact_lookup`, `multi_chunk_synthesis`, `tail_retrieval`, `comparison`, `abstention_probe`) cached 24h in Redis. Queue 1–10 queries from pasted lines, AI suggestions, or imported `.json`, control `0s / 3s / 6s` pacing, Pause/Resume/Skip/Stop, auto-pause on HTTP 429 or budget caps, and review the **Batch Summary Scorecard** (answerable verdicts split from Abstention Pass Rate, avg TTFT/latency, judge means, total USD spend, `Expected Facts %`, and Markdown/JSON export).
- **Persisted Benchmark Reports (`M18` — `/api/v1/results` & `/results/{id}`):** Save/Publish reports directly from the Batch Runner or CLI (plus local-dev admin **Publish to Prod** via `POST /api/v1/results/{id_or_slug}/publish-to-prod`), browse the public/private report directory at `/results`, and inspect `/results/{id}` or `/results/{slug}` with Markdown conclusions, **5-Bucket Failure Taxonomy**, **Stage Latency Breakdown**, **Quality-vs-Cost Pareto**, **Query Suite Heatmap**, CSV export, and expandable chunk/near-miss trial drill-down.
- **CLI RAG Benchmark Runner (`M19` — `scripts/rag_bench.py`) & Experiment Skills:** Run reproducible, git-tracked, Baseline-First experiments under `experiments/<date>-<slug>/` (`validate`, `dry-run`, `suggest-questions`, `retrieve`, resumable `--max-usd`-capped `run`, offline `analyze`, and `publish`), paired with `.agents/skills/rag-design` and `.agents/skills/rag-run`.
- **1-Click Golden Eval Export (`DeepEval`):** Export any Arena run straight to a `tests/evals/golden_dataset.json` case with auto-mined `expected_facts` and offline `@pytest.mark.eval` verification.

### 6. 2D Vector Map, Langfuse Telemetry & `$0/mo` Serverless Hardening
- **2D Embedding Space Vector Map (`M10`):** Projects an index's 768-dim chunk embeddings (plus the active query vector) into interactive 2D space via pure-NumPy SVD PCA (`GET /api/v1/documents/{document_id}/indexes/{index_id}/projection`), cached in Redis per index with Top-K & Near-Miss overlays (including Parent-Child hydration matching), Side A/B switching, and a fullscreen zoom/pan modal.
- **Hierarchical Langfuse Traces:** Every Arena run logs `arena_run` → `retrieval_*` (with funnel counts & near-miss rank shifts) → `generation_a` / `generation_b` (with native `completionStartTime` TTFT) → `llm_judge` (`GENERATION` observation rolling up judge tokens/USD cost + native numeric `scores[]`). Degrades gracefully to typed no-ops when Langfuse keys are unset.
- **Hardened Serverless `$0/mo` Deployment:** Single multi-stage Docker container (FastAPI + built React 19 SPA + pre-baked FlashRank ONNX weights) tuned for **Google Cloud Run** (`8080`, scale-to-zero) and **Render**, with Bearer JWT auth (`ADMIN_JWT_TTL_HOURS`, optional iframe embedding), defense-in-depth HTTP headers (`Content-Security-Policy`, `Strict-Transport-Security`, `Permissions-Policy`), dependency-free `/livez` liveness (used by Docker `HEALTHCHECK` and Render `healthCheckPath`) + cached `/api/v1/health`, read-only seeded demos, 24h guest document TTL / 30d private report TTL, `SessionCleanupWorker` defaulting to `SESSION_CLEANUP_INTERVAL_SECONDS=21600` (decoupled from `STALE_INDEX_TIMEOUT_SECONDS=900`) plus orphaned LangGraph checkpoint cleanup so Neon compute can suspend when idle, Redis sliding-window rate limits, and a daily global USD spend circuit breaker.

---

## System Architecture

```mermaid
flowchart LR
    U[PDF / MD / TXT Upload] --> P["DocumentParser<br/>pymupdf4llm + Spatial Cleanup<br/>+ Offline Figure Extraction"]
    P --> LG["LangGraph Profiler Agent<br/>5-Zone Analysis + HITL interrupt"]
    LG -->|Approve or Preset| IDX["Async Indexing Pipeline<br/>4 Strategies + KV Tables<br/>+ Lazy Vision AI + Redis Cache"]
    IDX -->|"768d Vectors + tsvector"| PG[("PostgreSQL 16 + pgvector<br/>Partial HNSW + GIN + Figures")]

    PG --> VMAP["2D Vector Map<br/>NumPy SVD PCA + Query Point"]
    Q["Arena Query / Batch / CLI Bench"] --> RET["Hybrid RRF Retrieval<br/>Dense + Sparse + Hydration"]
    PG <--> RET
    RET --> RR["Reranker Registry<br/>FlashRank ONNX / LLM Listwise<br/>+ Near-Miss Cutoff"]
    RR --> PAR["asyncio.TaskGroup SSE<br/>Side A & Side B Concurrent"]
    PAR -->|"Gemini / OpenRouter"| J["Parallel LLM-as-a-Judge<br/>+ Citation & Rules Audit"]
    J --> LF["Langfuse Cloud / Local<br/>Traces, TTFT & Scores"]
    J --> REP["Persisted Reports<br/>/api/v1/results -> /results/id"]
```

---

## The 3-Pane Workbench

Styled in a compact **Charcoal Dark** layout (`M23`) with floating Left and Right sidepanels (popup-button `SectionModal` sections), an open Arena canvas, and preserved Workbench state across `/results` navigation:

| Pane | Purpose & Key Capabilities |
| :--- | :--- |
| **Left — Documents & Profiler** | Workspace selector (read-only seeded Demos + per-session Uploads), drag-and-drop upload (`<= 10 MB`), **Document Instructions** card (`M9`), collapsible `Document Structure` telemetry, calibrated Profiler recommendation & Risk/Trade-offs card, HITL Approval form, saved **Chunking Presets**, opt-in **Preprocessing** toggles (`Strip Headers & Footers`, `Normalize Dot Leaders`, `Compress Tables (Key-Value)`, `Index Figures (Vision AI)`), custom strategy renaming, and multi-strategy progress & retry controls. |
| **Center — 3-Mode Arena & Batch** | `Model A vs B`, `Strategy A vs B`, and `Pipeline Ablation` modes; floating blurred `Configure A / B` drawer (`Clean Baseline`, `Reset Defaults`, `Copy A → B`, `Swap A ↔ B`, saved **Pipeline Presets**, per-side **Prompt A vs B** override) and `Batch` drawer; quick `Doc Rules` toggle; on-demand `Suggest Questions`; side-by-side Markdown streaming with clickable `[n]` citations, collapsible batch group containers & setup-change/session dividers, verdict accent strips, `Retry`, `Rerun`, `Export Eval`, `Open in Langfuse`, **Batch Summary Scorecard**, **Save / Publish Report**, and `/results` analytics hub link. |
| **Right — Telemetry & Benchmarks** | 3 tabs: **Inspector** (`EvalVerdictCard` score bars & fallback diagnostics, `LatencyBreakdown` retrieval/TTFT/LLM waterfall, `ChunksInspector` with Selected Top-K vs Near-Miss Cutoff, citation sync & clickable **PDF Figure Previews**), **Vector Map** (2D NumPy SVD PCA scatter plot with query projection, Top-K/Near-Miss overlays, Side A/B switcher & fullscreen zoom/pan modal), and **Benchmarks** (server-side SQL aggregate charts with `All / Baseline / Prompted` instructions filter). |

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend API** | Python 3.12+, FastAPI, Uvicorn, Pydantic v2 (`ConfigDict`, Discriminated Unions), `pydantic-settings`, `structlog`, `PyJWT`, `tenacity` |
| **AI, Vision & Agents** | `langgraph` (`StateGraph`, `AsyncPostgresSaver`), `google-genai` (Gemini LLM, Vision & 768d embeddings), `openai` (`AsyncOpenAI` for OpenRouter LLM, Vision & embeddings), `numpy` (10-page DBSCAN spatial cleanup & 2D SVD PCA projection), local ONNX `flashrank` registry (4 curated models) + table-aware `LLMListwiseReranker`, `tiktoken` |
| **Database & Cache** | PostgreSQL 16 + `pgvector` (SQLAlchemy 2.0 async `asyncpg`, Alembic migrations, `psycopg` checkpointer, Neon SSL + pre-ping ready), Redis 8 (`redis.asyncio`, Upstash `rediss://` TLS ready) |
| **Document Parsing** | `pymupdf` & `pymupdf4llm` (digital PDFs with `PageSpan` offsets, optional spatial cleanup, offline raster/vector figure extraction), UTF-8 `.md` and `.txt` |
| **Frontend SPA** | Vite 6, React 19, TypeScript (`strict: true`), Tailwind CSS v4, Lucide Icons, `react-markdown` + `remark-gfm`, interactive SVG scatter plot & `/results` analytics charts, native `fetch` + `ReadableStream` SSE client |
| **Observability & Quality** | Langfuse SDK v3+, offline `deepeval` golden suite (`@pytest.mark.eval`), `scripts/rag_bench.py` CLI harness, `uv`, `ruff`, `mypy --strict`, `pytest`, `pytest-asyncio` |

---

## Quick Start

### 1. Local Development (Backend + Docker Infra + Frontend)

```bash
# 1. Configure environment (set GEMINI_API_KEY and optional OPENROUTER_API_KEY / LANGFUSE_*)
cp .env.example .env

# 2. Start PostgreSQL (pgvector) and Redis
docker compose up -d

# 3. Install Python dependencies & apply Alembic migrations
uv sync
uv run alembic upgrade head

# 4. Run the FastAPI backend (port 8000)
uv run uvicorn chunk_me.main:create_app --factory --reload --port 8000
```

In a second terminal, start the React Vite dev server (proxies `/api` to `localhost:8000`):

```bash
cd frontend
npm install
npm run dev
```

- Open `http://localhost:5173` and sign in with `DEMO_PASSCODE` from `.env` (default: `chunkme-demo`) or your configured `ADMIN_PASSCODE`.
- Open `http://localhost:5173/results` to browse the public interactive benchmark showcase and saved reports directory (no passcode needed for public reports).

> **Optional Local Langfuse:** Start self-hosted Langfuse with `docker compose --profile observability up -d`, or point `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` at Langfuse Cloud (`https://cloud.langfuse.com`). Leave Langfuse keys unset for safe no-op tracing.

### 2. CLI Benchmark Workflow (`experiments/`)

```bash
# Validate configs.json, questions.json, and Baseline-First invariants offline
uv run python scripts/rag_bench.py validate experiments/<date>-<slug>

# Estimate index jobs, query counts, USD spend range, and wall-clock time offline
uv run python scripts/rag_bench.py dry-run experiments/<date>-<slug>

# Execute resumable Arena batches with a hard spend cap, analyze offline, and publish
uv run python scripts/rag_bench.py run experiments/<date>-<slug> --max-usd 0.50
uv run python scripts/rag_bench.py analyze experiments/<date>-<slug>
uv run python scripts/rag_bench.py publish experiments/<date>-<slug>
```

See [experiments/_template/README.md](experiments/_template/README.md) to scaffold a new experiment, or use the paired `.agents/skills/rag-design` and `.agents/skills/rag-run` skills.

### 3. Quality Gates & Tests

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v                          # Fast unit + integration suite (live DeepEval skipped)
uv run pytest tests/evals -v --run-evals  # Run offline DeepEval golden suite (requires LLM key)
cd frontend && npm run lint:boundaries && npm run build  # Import boundary check + TypeScript typecheck + Vite production bundle
```

### 4. Production Single-Container Build (`$0/mo` Docker)

```bash
docker build -t chunk-me:prod .
docker run --rm -p 8080:8080 --env-file .env.prod chunk-me:prod
```

The production image builds the Vite bundle, pre-downloads FlashRank ONNX weights so cold starts need zero runtime downloads, and serves both the API and SPA via FastAPI on `${PORT:-8080}`. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for **Google Cloud Run + Neon + Upstash** (and Render fallback) setup.

---

## Roadmap Snapshot

| Status | Milestones | Scope |
| :--- | :--- | :--- |
| **Shipped** | **M1 – M11, M13 – M16, M18 – M20, M22 – M26** | Auth/Rate-Limit/SSE Foundation, Polymorphic Chunking + Async Ingestion, Hybrid RRF + FlashRank, Calibrated LangGraph HITL Profiler + Demo Seed, 3-Mode Parallel Arena + Ablation, Langfuse + Live Judge + DeepEval Suite, Docker `$0/mo` Deployment, Near-Miss Cutoff Inspector + Golden Eval Export, Document Custom Instructions + Prompt A/B (**M9**), 2D Embedding Vector Map (**M10**), Synthetic Query Generator + Batch Runner & Scorecard (**M11**), Profiler Calibration (**M13**), Spatial PDF Cleanup + Dot-Leader Normalization + Validated KV Table Indexing (**M14**), PDF Figure Extraction & Cached Vision Indexing (**M15**), Configurable Reranker Registry & LLM Listwise Reranker (**M16**), Persisted Benchmark Reports & `/results/{id}` Analytics UI (**M18**), CLI RAG Benchmark Runner & Experiment Skills (**M19**), Modular Refactoring (**M20**), Hybrid Agent Governance & Empirical Process Metrics (**M22**), NotebookLM-inspired Charcoal Dark compact UI redesign (**M23**), PostgreSQL query, index & storage optimization (**M24**), Test suite optimization & dead `sse_demo` removal (**M25**), PDF Figure Extraction RAG Quality Fix & Reliability / UX / CI Hardening (**M26**), plus Custom Strategy Names & Config Presets CRUD |
| **Planned** | **M12, M21** | Client-Side Chunk Highlighting in `ChunksInspector` ([M12](docs/plan/milestone-12-chunk-highlighting.md)), Automated Frontend Test Suite & Cloud Run Proxy Client-IP Observability ([M21](docs/plan/milestone-21-frontend-tests-proxy-observability.md)) |
| **Needs Discussion** | **M17** | Permission-Aware RAG (RBAC & Pre-Retrieval Metadata Filtering) ([M17](docs/plan/milestone-17-permission-aware-rag.md)) |

See [docs/PLAN.md](docs/PLAN.md#1-milestone-index) for the authoritative master milestone index and per-milestone blueprint links.

---

## Documentation Hub

- [**docs/SPEC.md**](docs/SPEC.md) — System specification, locked-in stack guardrails, and architectural invariants
- [**docs/RAG_CONFIG_SPEC.md**](docs/RAG_CONFIG_SPEC.md) — Complete user-tunable RAG configuration reference (all strategies, retrieval/prompt knobs, model catalog, presets, and AI experimentation playbook)
- [**docs/PLAN.md**](docs/PLAN.md) — Master milestone index, PostgreSQL schema summary, deferred V2 backlog, and technical gotchas
- [**docs/DEPLOYMENT.md**](docs/DEPLOYMENT.md) — Production deployment guide (Google Cloud Run, Neon Postgres, Upstash Redis, Render)
- [**experiments/_template/README.md**](experiments/_template/README.md) — Reproducible CLI RAG benchmark experiment template (`rag_bench.py`)
- [**docs/DEV_LOG.md**](docs/DEV_LOG.md) — Per-milestone engineering decisions, trade-offs, and verification logs
- [**docs/ENGINEERING_CHALLENGES.md**](docs/ENGINEERING_CHALLENGES.md) — Real-world RAG failure modes & production post-mortems
- [**AGENTS.md**](AGENTS.md) — Engineering standards, strict typing rules, and Definition of Done

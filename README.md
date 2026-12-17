<div align="center">

# ChunkMe — Adaptive RAG & Model Arena Workbench

**Inspect, benchmark, and debug every stage of Retrieval-Augmented Generation — from PDF structure profiling and polymorphic chunking to Hybrid RRF + FlashRank reranking, side-by-side LLM streaming, live LLM-as-a-Judge evals, and full Langfuse observability.**

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688?style=flat-square&logo=fastapi&logoColor=white)](src/chunk_me/main.py)
[![React 19 + TS](https://img.shields.io/badge/React_19-TypeScript_Strict-61DAFB?style=flat-square&logo=react&logoColor=black)](frontend/package.json)
[![PostgreSQL + pgvector](https://img.shields.io/badge/PostgreSQL-pgvector_HNSW_%2B_FTS-4169E1?style=flat-square&logo=postgresql&logoColor=white)](src/chunk_me/services/retrieval.py)
[![LangGraph](https://img.shields.io/badge/LangGraph-HITL_Profiler-1C3C3C?style=flat-square)](src/chunk_me/agents/profiler.py)
[![FlashRank ONNX](https://img.shields.io/badge/FlashRank-Local_ONNX_Reranker-FF6F00?style=flat-square)](src/chunk_me/services/reranker.py)
[![Langfuse](https://img.shields.io/badge/Langfuse-Tracing_%26_Scores-000000?style=flat-square)](src/chunk_me/observability/langfuse_client.py)
[![Deploy $0/mo](https://img.shields.io/badge/Docker-Cloud_Run_%2F_Render-099CEC?style=flat-square&logo=docker&logoColor=white)](Dockerfile)

</div>

---

ChunkMe is an end-to-end **AI Engineering Workbench** built for engineers who want proof—not guesswork—about why a RAG pipeline succeeds or hallucinates. Upload a technical PDF, Markdown, or text file (or jump straight into pre-indexed demo workspaces), let the Human-in-the-Loop LangGraph Profiler analyze its structure, index multiple chunking strategies side-by-side, and run controlled A/B comparisons or batch evaluation suites with instant citation audits, near-miss cutoff telemetry, and trace links into Langfuse.

---

## What This Beast Is Capable Of

### 1. Calibrated Human-in-the-Loop Ingestion Profiler (`LangGraph`)
- **5-Zone Stratified Document Analysis:** Samples early (`10%`), early-mid (`30%`), middle (`50%`), late-mid (`70%`), and appendix (`90%`) bands plus the densest code/table hotspot — detecting multi-page Python/C/PIO code listings even without Markdown fences (`late_code_ratio`, `max_code_block_tokens`, `paragraph_token_p95`).
- **PostgreSQL-Checkpointed Approval (`interrupt()`):** Pauses between recommendation and indexing via `AsyncPostgresSaver` (`psycopg`) so you can inspect the reasoning, toggle a **1-click alternative strategy**, or customize any parameter before embedding begins.
- **Calibrated Confidence & Risk Guardrails:** Replaces naive LLM confidence with deterministic rubric tiers (`High`, `Medium`, `Low`), transparent `calibration_factors`, bounded `Semantic` `max_chunk_size` ceilings on code/table-heavy manuals, and actionable quota/trade-off warnings.

### 2. Polymorphic Multi-Strategy Chunking & Quota-Resilient Indexing
- **4 Strategy Variants (Pydantic v2 Discriminated Union):**
  - `Recursive` — Token-bounded splitting with customizable separator hierarchy.
  - `Parent-Child` — Embed & search crisp child snippets (`child_chunk_size`) while optionally hydrating full parent passages (`parent_chunk_size`, `parent_overlap`) for LLM context.
  - `Semantic Breakpoints` — Embedding-similarity boundary splitting with adaptive probe windowing on large PDFs to reduce API calls.
  - `Markdown Header` — Hierarchy-aware ATX header splitting (`#`–`######`) with breadcrumb preservation and zero orphan header-only chunks.
- **Dual Embedding Providers (768 dims) & Incremental Resume:** Choose **Google Gemini** (`gemini-embedding-001`) or **OpenRouter** (`openai/text-embedding-3-small`) per strategy, backed by **per-batch Redis vector caching** (`embedding_cache`) and `retryDelay`-aware HTTP 429 handling so failed jobs resume from cached batches on **Retry**.
- **Optional `[Document | Section]` Contextual Prefix** and canonical deduplication by `(document_id, config_hash)`.

### 3. Hybrid Search, Local ONNX Reranking & Near-Miss Cutoff Inspector
- **Single-Query PostgreSQL RRF Engine:** Combines **Dense Vector** (`pgvector` partial HNSW cosine similarity) and **Sparse BM25/FTS** (`tsvector` GIN with automatic relaxed-OR fallback on verbose natural-language queries) via **Reciprocal Rank Fusion (RRF)**.
- **Zero-PyTorch Local Reranking:** Cross-encoder reranking with `flashrank` (`ms-marco-MiniLM-L-12-v2`) offloaded cleanly via `asyncio.to_thread(...)`, supporting both `Child → Parent` and `Parent Passage` rerank targets.
- **Near-Miss "Cutoff Line" Visibility:** Every retrieval snapshot separates **Selected Top-K Chunks** from excluded runner-ups (`rerank_cutoff`, `rrf_cutoff`, `token_budget`), recording exact rank shifts, RRF/rerank scores, and token counts in both the UI and Langfuse.

### 4. 3-Mode Side-by-Side Arena (`Model A vs B`, `Strategy A vs B`, `Pipeline Ablation`)
- **8 Curated Models Across Gemini & OpenRouter:** Native **Google Gemini** (`gemini-3.5-flash-lite`, `gemini-3.5-flash`, `gemini-3.8-flash`) and **OpenRouter** (`anthropic/claude-haiku-5.5`, `openai/gpt-4o-mini`, `meta-llama/llama-3.3-70b-instruct`, `deepseek/deepseek-v3.2`, `deepseek/deepseek-chat-v3-0324`).
- **One-Click Experiment Presets & Full Pipeline Knobs:** Test `Hybrid vs Dense`, `FlashRank ON vs OFF`, `Hydration ON vs OFF`, `Strict vs Free Citations`, `Top-K`, `Max Context Tokens`, `Context Order` (`Relevance`, `Doc Order`, `Lost-in-Middle`), `Temperature`, `Max Tokens`, `RRF K`, and `FTS Mode` (`Strict Only`, `Strict + OR Fallback`, `Always OR`). See [**docs/RAG_CONFIG_SPEC.md**](docs/RAG_CONFIG_SPEC.md) for all tunable parameters, ranges, and defaults.
- **True Parallel Multiplexed SSE (`asyncio.TaskGroup`):** Streams Side A and Side B concurrently over one `POST` `ReadableStream` with **per-side error isolation**, live **TTFT**, total latency, token counts, USD cost, clickable inline `[n]` citation highlighting, and single-side **Retry**.

### 5. Live LLM-as-a-Judge, Synthetic Query Generator & Batch Evaluation Suite
- **Decoupled Evidence-First Judge:** Evaluates Side A and Side B independently in parallel (`_SingleSideJudgeOutput`: `abstention`, `unsupported_claims`, `missing_details`, `notes` before numeric scores) plus programmatic `[n]` citation auditing, preventing cross-side context bleed and position bias. Includes OpenRouter strict `json_schema` mode + 1-shot validation repair retry and `Run AI Judge: Off` for fast latency-only runs.
- **On-Demand Synthetic Question Generator:** Generates 5 stratified, categorized evaluation probes (`Fact`, `Synthesis`, `Tail`, `Compare`, `Abstention`) across the document via Gemini -> OpenRouter fallback with 24h Redis caching.
- **Sequential Batch Runner & Pinned Scorecard:** Queue 1–10 queries from pasted lines, AI suggestions, or imported `.json` (`golden_dataset.json` / exported eval cases), control `0s / 3s / 6s` pacing, Pause/Resume/Skip/Stop, auto-pause safely on HTTP 429 or budget caps, and review the **Batch Summary Scorecard** (win tallies, avg TTFT/latency, judge means, total USD spend, client-side `Expected Facts %`, and Markdown/JSON export).
- **1-Click Golden Eval Export (`DeepEval`):** Export any Arena run straight to a `tests/evals/golden_dataset.json` case with auto-mined `expected_facts` and offline `@pytest.mark.eval` verification.

### 6. End-to-End Langfuse Telemetry & `$0/mo` Serverless Architecture
- **Hierarchical Langfuse Traces:** Every Arena run logs `arena_run` → `retrieval_*` (with funnel counts & near-miss rank shifts) → `generation_a` / `generation_b` (with native `completionStartTime` TTFT) → `llm_judge` (`GENERATION` observation rolling up judge tokens/USD cost + native numeric `scores[]`). Degrades gracefully to typed no-ops when Langfuse keys are unset.
- **Serverless `$0/mo` Deployment:** Single multi-stage Docker container (FastAPI + built React 19 SPA + pre-baked FlashRank ONNX weights) tuned for **Google Cloud Run** (`8080`, scale-to-zero) and **Render**, with Bearer JWT auth (optional iframe embedding), read-only seeded demos, 24h guest TTL vs persistent admin uploads, Redis sliding-window rate limits, and a daily global USD spend circuit breaker.

---

## System Architecture

```mermaid
flowchart LR
    U[PDF / MD / TXT Upload] --> P[DocumentParser<br/>pymupdf4llm + PageSpans]
    P --> LG[LangGraph Profiler Agent<br/>5-Zone Analysis + HITL interrupt]
    LG -->|Approve or Customize| IDX[Async Indexing Pipeline<br/>4 Strategies + Redis Cache]
    IDX -->|768d Vectors + tsvector| PG[(PostgreSQL 16 + pgvector<br/>Partial HNSW + GIN)]

    Q[Arena Query / Batch Runner] --> RET[Hybrid RRF Retrieval<br/>Dense + Sparse + Hydration]
    PG <--> RET
    RET --> FR[FlashRank ONNX Reranker<br/>Top-K + Near-Miss Cutoff]
    FR --> PAR[asyncio.TaskGroup SSE<br/>Side A & Side B Concurrent]
    PAR -->|Gemini / OpenRouter| J[Parallel LLM-as-a-Judge<br/>+ Citation Audit]
    J --> LF[Langfuse Cloud / Local<br/>Traces, TTFT & Scores]
```

---

## The 3-Pane Workbench

| Pane | Purpose & Key Capabilities |
| :--- | :--- |
| **Left — Documents & Profiler** | Workspace selector (read-only seeded Demos + per-session Uploads), drag-and-drop upload (`<= 10 MB`), collapsible `Document Structure` telemetry, calibrated Profiler recommendation & Risk/Trade-offs card, HITL Approval form, multi-strategy progress & retry controls. |
| **Center — 3-Mode Arena & Batch** | `Model A vs B`, `Strategy A vs B`, and `Pipeline Ablation` modes; 1-click experiment presets; floating blurred `Configure A / B` and `Batch` drawers; on-demand `Suggest Questions`; side-by-side Markdown streaming with clickable `[n]` citations, `Retry`, `Rerun`, `Export Eval`, `Open in Langfuse`, and `Batch Summary Scorecard`. |
| **Right — Telemetry & Benchmarks** | **Run Inspector** (`EvalVerdictCard` score bars & fallback diagnostics, `LatencyBreakdown` retrieval/TTFT/LLM waterfall, `ChunksInspector` with Selected Top-K vs Near-Miss Cutoff & click-to-highlight citation sync) and **Benchmarks** (session-wide model/strategy aggregate charts). |

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend API** | Python 3.12+, FastAPI, Uvicorn, Pydantic v2 (`ConfigDict`, Discriminated Unions), `pydantic-settings`, `structlog`, `PyJWT`, `tenacity` |
| **AI & Agents** | `langgraph` (`StateGraph`, `AsyncPostgresSaver`), `google-genai` (Gemini LLM + 768d embeddings), `openai` (`AsyncOpenAI` for OpenRouter LLM + embeddings), local ONNX `flashrank` (`ms-marco-MiniLM-L-12-v2`), `tiktoken` |
| **Database & Cache** | PostgreSQL 16 + `pgvector` (SQLAlchemy 2.0 async `asyncpg`, Alembic migrations, `psycopg` checkpointer, Neon SSL + pre-ping ready), Redis 8 (`redis.asyncio`, Upstash `rediss://` TLS ready) |
| **Document Parsing** | `pymupdf` & `pymupdf4llm` (digital PDFs with `PageSpan` offsets), UTF-8 `.md` and `.txt` |
| **Frontend SPA** | Vite 6, React 19, TypeScript (`strict: true`), Tailwind CSS v4, Lucide Icons, `react-markdown` + `remark-gfm`, native `fetch` + `ReadableStream` SSE client |
| **Observability & Quality** | Langfuse SDK v3+, offline `deepeval` golden suite (`@pytest.mark.eval`), `uv`, `ruff`, `mypy --strict`, `pytest`, `pytest-asyncio` |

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

Open `http://localhost:5173` and sign in with `DEMO_PASSCODE` from `.env` (default: `chunkme-demo`) or your configured `ADMIN_PASSCODE`.

> **Optional Local Langfuse:** Start self-hosted Langfuse with `docker compose --profile observability up -d`, or point `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` at Langfuse Cloud (`https://cloud.langfuse.com`). Leave Langfuse keys unset for safe no-op tracing.

### 2. Quality Gates & Tests

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v                          # Fast unit + integration suite (live DeepEval skipped)
uv run pytest tests/evals -v --run-evals  # Run offline DeepEval golden suite (requires LLM key)
cd frontend && npm run build              # TypeScript typecheck + Vite production bundle
```

### 3. Production Single-Container Build (`$0/mo` Docker)

```bash
docker build -t chunk-me:prod .
docker run --rm -p 8080:8080 --env-file .env.prod chunk-me:prod
```

The production image builds the Vite bundle, pre-downloads FlashRank ONNX weights so cold starts need zero runtime downloads, and serves both the API and SPA via FastAPI on `${PORT:-8080}`. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for **Google Cloud Run + Neon + Upstash** (and Render fallback) setup.

---

## Roadmap Snapshot

| Status | Milestones | Scope |
| :--- | :--- | :--- |
| **Shipped** | **M1 – M8, M11, M13, M14, M16** | Auth/Rate-Limit/SSE Foundation, Polymorphic Chunking + Async Ingestion, Hybrid RRF + FlashRank, Calibrated LangGraph HITL Profiler + Demo Seed, 3-Mode Parallel Arena + Ablation, Langfuse + Live Judge + DeepEval Suite, Docker `$0/mo` Deployment, Near-Miss Cutoff Inspector + Golden Eval Export, Synthetic Query Generator + Batch Runner & Scorecard, Spatial PDF Cleanup + Dot-Leader Normalization + Key-Value Table Indexing, Configurable Reranker Registry & LLM Listwise Reranker |
| **Planned** | **M9, M10, M12, M15** | Document-Level Custom Instructions + Prompt A/B ([M9](docs/plan/milestone-09-document-instructions.md)), 2D Embedding Vector Map ([M10](docs/plan/milestone-10-vector-map.md)), Client-Side Chunk Highlighting ([M12](docs/plan/milestone-12-chunk-highlighting.md)), PDF Figure Extraction & Cached Multimodal Vision Indexing ([M15](docs/plan/milestone-15-figure-vision-indexing.md)) — see [docs/PLAN.md](docs/PLAN.md#1-milestone-index) for full status including M17 |

---

## Documentation Hub

- [**docs/SPEC.md**](docs/SPEC.md) — System specification, locked-in stack guardrails, and architectural invariants
- [**docs/RAG_CONFIG_SPEC.md**](docs/RAG_CONFIG_SPEC.md) — Complete user-tunable RAG configuration reference (all strategies, retrieval/prompt knobs, model catalog, presets, and AI experimentation playbook)
- [**docs/PLAN.md**](docs/PLAN.md) — Master milestone index, PostgreSQL schema summary, and technical gotchas
- [**docs/DEPLOYMENT.md**](docs/DEPLOYMENT.md) — Production deployment guide (Google Cloud Run, Neon Postgres, Upstash Redis, Render)
- [**docs/DEV_LOG.md**](docs/DEV_LOG.md) — Per-milestone engineering decisions, trade-offs, and verification logs
- [**docs/ENGINEERING_CHALLENGES.md**](docs/ENGINEERING_CHALLENGES.md) — Real-world RAG failure modes & production post-mortems
- [**docs/IMPROVEMENTS.md**](docs/IMPROVEMENTS.md) — Open security hardening & technical debt backlog
- [**AGENTS.md**](AGENTS.md) — Engineering standards, strict typing rules, and Definition of Done

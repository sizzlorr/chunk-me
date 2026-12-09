# PROJECT SPECIFICATION: ChunkMe — Adaptive RAG & Model Arena Workbench

## 1. Mission & Engineering Philosophy
We are building **ChunkMe** — a production-grade, deployable AI Engineering workbench for evaluating RAG chunking strategies, adaptive document ingestion, and side-by-side LLM model comparison with live observability and automated evaluation metrics.

**CRITICAL OPERATING MODE (Educational & Incremental Co-Development):**
- The human developer is an experienced Senior Frontend/TypeScript engineer transitioning into **AI Engineering (Python + TS)**.
- **Strict Step-by-Step Execution:** NEVER generate the entire project or multiple phases at once. We work strictly **one Milestone at a time**. At the end of each Milestone, STOP, summarize what was built, and wait for explicit human code review and approval before moving to the next Milestone.
- **Code Clarity & Typing:** Write clean, idiomatic, production-ready Python 3.12+ with strict type annotations (`mypy` / `pyright` compliant), clear docstrings explaining architectural intent (e.g., *why* a semaphore, transaction, or reducer is used), and zero over-engineering.
- **Living Documentation (`DEV_LOG.md`):** After completing EVERY Milestone, append a structured entry to `DEV_LOG.md` in the root directory. Each entry must include:
  1. **Milestone Goal & Architecture Decisions** (what was built and why this approach was chosen over alternatives).
  2. **Key Files & Code Walkthrough** (where the core logic lives and how data flows).
  3. **Python / AI Engineering Concepts Applied** (e.g., `asyncio.TaskGroup`, Pydantic Discriminated Unions, RRF SQL query, LangGraph `interrupt`, etc.).
  4. **Verification Steps** (exact commands to run tests, linters, and manually verify the milestone).
  5. **Agent's Critical Reflection & Trade-offs** (honest engineering thoughts on current limitations, bottlenecks, and shortcuts).
  6. **Future Improvements** (concrete ideas on how to upgrade this milestone in a v2 / high-scale production setup).

---

## 2. Target Tech Stack
- **Backend:** Python 3.12+, FastAPI, Uvicorn, Pydantic v2, `pydantic-settings`, `structlog`, `PyJWT` (signed Bearer JWT auth)
- **Package & Quality Tooling:** `uv`, `ruff` (lint + format), `mypy` (`--strict`), `pytest`, `pytest-asyncio`, `httpx`
- **Database & Cache:** PostgreSQL 16 with `pgvector` extension (`SQLAlchemy 2.0 async` + `asyncpg` + `Alembic`; Neon Postgres SSL + `pool_pre_ping` ready), Redis (`redis.asyncio`; Upstash `rediss://` TLS ready for embedding caching, rate limiting, and budget caps)
- **Document Parsing:** `pymupdf` / `pymupdf4llm` (digital PDFs), Markdown (`.md`), plain text (`.txt`), max ~10MB; extracted normalized text & structural metadata stored directly in PostgreSQL (no S3/MinIO)
- **AI & Orchestration:**
  - `LangGraph` (`StateGraph` + `AsyncPostgresSaver` via `psycopg` + HITL `interrupt()`)
  - Clean `LLMProvider` protocol supporting **Google Gemini** (`google-genai`) and **OpenRouter** (`openai.AsyncOpenAI`)
  - **Embeddings:** Gemini Embeddings (`gemini-embedding-001` at **768 dims** via MRL, `RETRIEVAL_DOCUMENT` / `RETRIEVAL_QUERY` task types) + Redis embedding cache
  - **Reranking:** Local ONNX Cross-Encoder (`flashrank` / `ms-marco-MiniLM-L-12-v2`) offloaded via `asyncio.to_thread` (no PyTorch bloat; weights pre-baked into production image)
- **Observability & Evals:** `Langfuse` Cloud (free tier default, with optional `--profile observability` local self-hosted service in `docker-compose.yml`), custom Pydantic structured-output `LLM-as-a-Judge` (Gemini Flash + programmatic `[n]` citation validation) for fast live Arena evals, plus `DeepEval` in the offline Milestone 6 `pytest` golden-dataset suite
- **Frontend:** Vite + React 19, TypeScript (strict), Tailwind CSS v4, Lucide Icons, native `fetch` `ReadableStream` SSE parser (added under `frontend/` in Milestone 4; Python backend stays at repo root)
- **Deployment Target ($0/mo):** Single multi-stage production `Dockerfile` (FastAPI serving built React SPA + pre-baked FlashRank ONNX weights on configurable `PORT`, e.g., `7860`) targeting **Hugging Face Spaces (16GB RAM Docker Space)** or **Render free tier**, backed by **Neon Postgres (`pgvector`)** and **Upstash Redis**

---

## 3. Core Product Features
1. **Access Control & Demo Workspace:**
   - Passcode / demo-invite gate issuing a signed **Bearer JWT** (`Authorization: Bearer <token>`, stored client-side for Hugging Face Spaces iframe compatibility where third-party cookies get blocked).
   - **2–3 pre-seeded read-only demo documents** already indexed across 2 contrasting chunking strategies for instant 1-click Arena testing.
   - **Per-session isolated user uploads** (`session_id` claim in JWT) with automatic TTL cleanup, protected by Redis sliding-window rate limits and a daily global budget cap.
2. **Polymorphic Chunking Configuration (Discriminated Union):**
   - Users and the Profiler Agent configure chunking via strategy-specific schemas keyed canonically by `(document_id, config_hash)`:
     - `recursive`: `chunk_size`, `chunk_overlap`, `separators` (custom user-defined list)
     - `parent_child`: `parent_chunk_size`, `child_chunk_size`, `child_overlap` (child chunks embedded/searched; parent chunks hydrated as LLM context and cited)
     - `semantic`: `breakpoint_threshold`, `min_chunk_size` (reuses Gemini 768d embeddings + Redis cache)
     - `markdown`: `headers_to_split_on`, `max_chunk_size`, `strip_headers`
3. **Ingestion Profiler Agent (LangGraph + Human-in-the-Loop):**
   - Extracts document structural features (page count, header density, tables/code blocks ratio, sample excerpts) without sending the whole file to an LLM.
   - Recommends a populated `ChunkingConfig` + reasoning via structured output.
   - Flow: `extract_features -> recommend_config -> interrupt(approval) -> enqueue_indexing_job` — pausing execution via LangGraph `interrupt()` so the user can approve or override parameters before async background chunking + batched embedding begins. Adding a 2nd/3rd strategy to an existing document uses a direct manual-index endpoint without re-running the Profiler.
4. **Hybrid Retrieval & Reranking Engine:**
   - **Single-document focus per query** (supporting multiple indexed strategies per document).
   - Stores chunks + metadata + strategy `config_hash` in PostgreSQL (`pgvector` partial HNSW index on `vector(768)` + `tsvector` GIN index).
   - Executes Hybrid Search combining Dense Vector similarity and Sparse BM25/FTS via Reciprocal Rank Fusion (RRF), followed by optional **FlashRank ONNX Cross-Encoder Reranking**, parent-child hydration, and full Retrieval Telemetry.
5. **Dual-Mode Side-by-Side Arena (Parallel Streaming):**
   - Toggle between **Model A vs Model B** (1 shared retrieval) and **Chunking Strategy A vs Strategy B** (same model, 2 parallel retrievals).
   - **Independent single-turn evaluation runs** (scrollable run history, avoiding divergent multi-turn chat state).
   - Streams responses from Side A and Side B concurrently over a single multiplexed `POST` SSE connection (`asyncio.TaskGroup`) with per-side error isolation, prompt-enforced `[1]`, `[2]` inline clickable citations, and real-time **TTFT (Time To First Token)**, total latency, token usage, and USD cost per side.
6. **Live Evals & Observability:**
   - Full LangGraph, Arena, and Judge tracing in **Langfuse** (Cloud default + optional local `--profile observability` compose service).
   - Fast (<2–3s) structured-output `LLM-as-a-Judge` (Gemini Flash) + programmatic `[n]` citation accuracy check triggered upon stream completion, streamed live over SSE (`eval_result`) with scores and a winner badge, logged to Langfuse, plus an offline **`DeepEval`** golden-dataset `pytest` suite.

---

## 4. Phased Implementation Plan (Milestones)

- **Milestone 1: Project Skeleton, Tooling, Auth & Async FastAPI Foundation (Backend Only)**
  - Clean up root Python repo (`chunk-me` with `uv`, `ruff`, `mypy --strict`, `pytest`, `pytest-asyncio`, `httpx`).
  - Create `docker-compose.yml` (PostgreSQL 16 + `pgvector`, Redis 7, plus optional `--profile observability` self-hosted Langfuse).
  - Set up FastAPI app with `lifespan` (Neon-ready async DB engine & Upstash-ready Redis pool), `pydantic-settings`, `structlog`, `/api/v1/health`, passcode-gate Bearer JWT auth (`/api/v1/auth/login`), Redis sliding-window rate limiter, and `/api/v1/sse/demo` multiplexed `asyncio.TaskGroup` SSE test endpoint.
  - Initialize `DEV_LOG.md` with Milestone 1 entry.

- **Milestone 2: Polymorphic Chunking Engine, DB Schema & Async Ingestion Pipeline (Backend Only)**
  - Implement Pydantic v2 Discriminated Union (`ChunkingConfig`), canonical `config_hash`, and strategy-specific splitters (`recursive`, `parent_child`, `semantic`, `markdown`).
  - Design SQLAlchemy 2.0 async models (`Document`, `DocumentIndex`, `Chunk`, `ArenaRun`) + Alembic initial migration (`pgvector` `vector(768)` partial HNSW index, `tsvector` GIN index).
  - Build `DocumentParser` (`pymupdf` / `pymupdf4llm`, `.md`, `.txt`, max ~10MB) storing normalized text & structural metadata in Postgres, and batched Gemini Embedding generation (`gemini-embedding-001` at 768 dims) with `asyncio.Semaphore` rate-limit control and Redis embedding cache.

- **Milestone 3: Hybrid Search (RRF), Parent-Child Hydration & FlashRank Reranking (Backend Only)**
  - Implement PostgreSQL CTE hybrid query combining `pgvector` cosine distance and `tsvector` full-text search via Reciprocal Rank Fusion (RRF).
  - Add local ONNX `FlashRankReranker` (`ms-marco-MiniLM-L-12-v2`) offloaded via `asyncio.to_thread`, parent-child chunk hydration, and Retrieval Telemetry (latency breakdown, raw RRF vs reranked scores).
  - Write integration tests with `pytest-asyncio`.

- **Milestone 4: LangGraph Ingestion Profiler Agent (HITL), Demo Seed & Frontend Shell (Part 1)**
  - **Backend:** Build lightweight document structure analyzer (`DocumentFeatures`), initial `GeminiProvider` structured-output client, and LangGraph `StateGraph` (`extract_features -> recommend_config -> interrupt(approval) -> enqueue_indexing_job`) with `AsyncPostgresSaver` (`psycopg`) checkpointer; add manual 2nd-strategy indexing endpoint and idempotent demo document seeder (2–3 pre-indexed read-only docs).
  - **Frontend (Part 1):** Initialize `frontend/` (Vite + React 19 + TypeScript strict + Tailwind v4); implement Passcode Login Gate (Bearer JWT), header with an interactive `ChunkMe` SVG/CSS logo that fractures into animated chunks on hover, and the Left Pane (demo doc selector, file upload, Profiler Agent recommendation card, dynamic polymorphic strategy form, HITL approval trigger, indexing progress, and "+ Add Strategy" flow).

- **Milestone 5: Dual-Mode Parallel Arena, Multiplexed SSE & Chat UI (Part 2)**
  - **Backend:** Complete `LLMProvider` gateway (`GeminiProvider` + `OpenRouterProvider` via `AsyncOpenAI`) with streaming, TTFT measurement, exact token counting, and USD cost calculation; build `ArenaService` supporting `model_comparison` (1 shared retrieval) and `strategy_comparison` (2 parallel retrievals) with concurrent dual streaming (`asyncio.TaskGroup`) over a single multiplexed `POST` SSE endpoint (`run_started`, `retrieval`, `delta`, `metrics`, `streams_done`, `eval_result`, `error`) and run history persistence.
  - **Frontend (Part 2):** Implement the Center Arena Pane with `Model A vs B` / `Strategy A vs B` mode toggle, native `fetch` `ReadableStream` SSE parser with Bearer auth, real-time side-by-side markdown streaming, TTFT/token/cost badges, clickable `[n]` chunk citations, and scrollable single-turn evaluation run history.

- **Milestone 6: Observability (Langfuse), Live & Offline Evals & Telemetry UI (Part 3)**
  - **Backend:** Wire Langfuse tracing across LangGraph nodes, Arena retrieval spans, dual LLM generations, and judge calls; implement fast (<2–3s) structured-output `LLM-as-a-Judge` + programmatic `[n]` citation check streamed as `eval_result` and scored in Langfuse; add offline `DeepEval` golden-dataset `pytest` suite (`@pytest.mark.eval`).
  - **Frontend (Part 3):** Implement the Right Telemetry Pane (retrieval latency breakdown waterfall, retrieved chunks inspector with raw vs reranked scores and click-to-highlight citation sync, Winner Badge + eval metric bars, and session eval benchmarks).

- **Milestone 7: Production Hardening & $0/mo Single-Container Deployment**
  - Add multi-stage production `Dockerfile` (Node Vite build + Python 3.12 `uv` + pre-baked FlashRank ONNX weights; FastAPI serving built React SPA on `${PORT:-7860}`), strict env validation, Redis daily budget circuit-breaker, anonymous-session TTL cleanup, iframe-compatible security headers, and Neon/Upstash deployment configs for **Hugging Face Spaces (16GB RAM Docker Space)** and **Render free tier**.

---

## 5. Immediate Action Required
The complete, milestone-by-milestone technical blueprint — including file trees, dependencies, database schema, API/SSE contracts, and verification commands — lives in [PLAN.md](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/docs/PLAN.md).

Start execution strictly **one Milestone at a time**, beginning with **Milestone 1** once the developer confirms the plan. Do not write application code until Milestone 1 is explicitly approved.

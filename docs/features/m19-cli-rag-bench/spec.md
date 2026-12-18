# Feature Spec: CLI RAG Benchmark Runner & `rag-design` / `rag-run` Experiment Skills

- **ID:** `m19`
- **Source:** [docs/plan/milestone-19-cli-rag-bench.md](../../plan/milestone-19-cli-rag-bench.md)
- **Branch:** `feat/m19-cli-rag-bench`
- **Date:** 2026-12-18

## 1. Objective
Build a deterministic HTTP/SSE RAG benchmark CLI (`scripts/rag_bench.py` backed by typed modules under `src/chunk_me/bench/`) and two paired project skills (`.agents/skills/rag-design/SKILL.md` and `.agents/skills/rag-run/SKILL.md`) that turn ad-hoc RAG experiments into a reproducible, git-tracked, Baseline-First scientific workflow publishing self-contained reports directly to `/results/{slug}`.

## 2. Scope & Non-Goals
- **In Scope:**
  - Gitignore rules for ephemeral binary/raw run artifacts (`experiments/**/*.pdf`, `experiments/**/runs/`, `experiments/**/.state.json`) while keeping `goal.md`, `questions.json`, `configs.json`, and `conclusions.md` git-trackable.
  - Typed Pydantic v2 experiment configuration, hybrid question set, checkpoint state, dry-run estimation, and analysis schemas under `src/chunk_me/bench/schemas.py`.
  - Deterministic offline analysis & 5-bucket failure taxonomy engine under `src/chunk_me/bench/analysis.py` (reusing M18 `classify_side_failure` and `compute_failure_taxonomy`).
  - Async `httpx` HTTP/SSE benchmark client under `src/chunk_me/bench/client.py` supporting auth, document reuse/upload, index reuse/creation/polling, `suggest-questions`, low-cost `retrieve` probes, `arena/stream` SSE parsing, `429 Retry-After` pacing, transient `5xx` retries, `--max-usd` circuit breaker, `.state.json` resume, and `/api/v1/results` publishing.
  - CLI runner `scripts/rag_bench.py` with `validate`, `dry-run`, `suggest-questions`, `retrieve`, `run`, `analyze`, and `publish` subcommands.
  - Paired human-in-the-loop skills `.agents/skills/rag-design/SKILL.md` and `.agents/skills/rag-run/SKILL.md`.
  - Offline unit tests in `tests/unit/test_bench_schemas.py`, `tests/unit/test_bench_analysis.py`, and `tests/unit/test_bench_client.py`.
- **Out of Scope / Non-Goals:**
  - Adding new Python runtime or dev dependencies (`httpx`, `pydantic`, `pydantic-settings` are already installed).
  - Adding new database tables, Alembic migrations, or modifying existing FastAPI backend endpoints.
  - Direct DB/LLM imports inside `rag_bench.py` bypassing the HTTP/SSE API.

## 3. Functional Requirements
1. **FR-1 (Git-Tracked Experiment Layout):** Support `experiments/<YYYY-MM-DD>-<slug>/` containing committed `goal.md`, `questions.json`, `configs.json`, and `conclusions.md`, while ignoring `*.pdf`, `runs/`, and `.state.json` via `.gitignore`.
2. **FR-2 (`configs.json` Shared + Batch Inheritance & Validation):** Allow `shared` metadata (`slug`, `title`, `document`, named `indexes` map of `ChunkingConfig`, `baseline_index`, `model`, `judge_model`, `run_eval`, `pipeline_defaults`) and `batches` (`id`, `label`, `mode`, `side_a`, `side_b`, optional `question_ids`, `judge_model`, `run_eval`). Deep-merge `side_a`/`side_b` onto `shared`, enforce explicit Baseline-First designation on every batch, and validate every batch offline against `ArenaStreamRequest` invariants (`model_comparison`, `strategy_comparison`, `ablation`).
3. **FR-3 (Hybrid `questions.json` Schema):** Support `{id, question, category, expect_abstention, rationale, source ("suggested"|"targeted"), expected_pages?, expected_facts?}`. Enforce unique IDs, require `expect_abstention=True` when `category="abstention_probe"`, and validate `batch.question_ids` cross-references. Forward `expect_abstention` on every Arena request.
4. **FR-4 (CLI Subcommands):** Provide `validate`, `dry-run`, `suggest-questions`, `retrieve`, `run`, `analyze`, and `publish` in `scripts/rag_bench.py`.
5. **FR-5 (Resilient HTTP/SSE Runner & Cost Guard):** Authenticate via `POST /api/v1/auth/login` using `--passcode` or `pydantic-settings` `.env` settings without ever printing tokens or passcodes. Handle `429` (`Retry-After` header with exponential fallback), transient `5xx` / transport errors, checkpoint `.state.json` and `runs/<batch_id>/<question_id>.json` atomically after each query, resume skipped completed queries, and halt cleanly before exceeding `--max-usd`.
6. **FR-6 (Deterministic Analysis & 5-Bucket Classifier):** Compute Answerable vs Abstention split metrics, optional deterministic `Recall@K` and `Hit@K` from `expected_pages` / `expected_facts`, p50/p95 stage latencies (`embed_ms`, `db_search_ms`, `rerank_ms`, `ttft_ms`, `total_ms`), exact USD spend (`metrics.cost_usd + telemetry.rerank_cost_usd` without double-counting shared retrieval), 5-bucket failure taxonomy (`reranker_demotion`, `cutoff_miss`, `retrieval_or_chunking_miss`, `synthesis_or_citation_error`, `abstention_error`), and compact `top_failure_slices` into `runs/analysis_summary.json`.
7. **FR-7 (Self-Contained Report Publishing):** `publish` validates `conclusions.md` is present and non-empty, assembles `BenchmarkReportCreate` (`BenchmarkReportPayload` + `experiment_meta`), posts to `POST /api/v1/results`, and prints the resulting `/results/{slug}` path.
8. **FR-8 (Paired Experiment Skills):** Provide `.agents/skills/rag-design/SKILL.md` (hypothesis alignment, optional `retrieve` probes, scaffolding, `validate` + `dry-run`, stop for approval) and `.agents/skills/rag-run/SKILL.md` (run with `--max-usd`, `analyze`, inspect failure slices, author grounded `conclusions.md`, `publish`).

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Every batch enforces explicit Baseline-First labeling (`is_baseline=True`, `"baseline"` in label, or matching `baseline_index`/`"baseline"`), and `ExperimentConfig.baseline_warnings()` surfaces warnings if a baseline index enables non-default ingestion flags (`contextual_prefix`, `strip_headers_footers`, `normalize_dot_leaders`, `table_format != "markdown"`). Baseline paths in the backend remain completely untouched.
- **Async / Concurrency:** HTTP/SSE client uses async `httpx.AsyncClient` with explicit timeouts, injectable async sleep (`asyncio.sleep`), bounded retries, and atomic temp-file writes for checkpoints.
- **Auth & Isolation:** Strictly uses Bearer JWT obtained from `/api/v1/auth/login` (never cookies); reuses existing `ready` indexes on read-only demo documents instead of attempting mutations; never accesses `os.environ` directly (uses `pydantic-settings`).
- **Observability:** Preserves `langfuse_trace_id` and `langfuse_trace_url` from Arena runs into snapshots and published `BenchmarkReportPayload` entries.
- **Stack Guardrails:** Zero new dependencies; no `litellm`, `torch`, `sentence-transformers`, `EventSource`, cookie auth, or `os.environ`.

## 5. API, Schema & Database Contracts
- **Backend Schemas (`src/chunk_me/schemas/` & `src/chunk_me/bench/schemas.py`):** Reuses `ChunkingConfig`, `compute_config_hash`, `SidePipelineConfig`, `ArenaStreamRequest`, `ArenaRunRead`, `RetrieveRequest`, `RetrieveResponse`, `SuggestQuestionsResponse`, `QuestionCategory`, `BenchmarkReportCreate`, `BenchmarkReportPayload`, `BenchmarkReportRunEntry`, `BenchmarkReportDetail`, `FailureTaxonomySummary`, and `validate_report_slug`.
- **API Endpoints (`src/chunk_me/api/v1/`):** Consumes existing `POST /api/v1/auth/login`, `GET /api/v1/documents`, `GET /api/v1/documents/{id}`, `POST /api/v1/documents/upload`, `POST /api/v1/documents/{id}/indexes`, `GET /api/v1/indexes/{id}`, `POST /api/v1/documents/{id}/suggest-questions`, `POST /api/v1/documents/{id}/retrieve`, `POST /api/v1/arena/stream`, `GET /api/v1/arena/runs`, and `POST /api/v1/results`. No backend endpoint modifications required.
- **Database / Alembic:** Zero new database tables or migrations.
- **Frontend Types & UI:** No frontend changes required (reuses M18 `/results/{slug}` UI).

## 6. Edge Cases & Failure Modes
- Missing or invalid `configs.json` / `questions.json` / `batch.question_ids` cross-references caught offline by `validate`.
- `model_comparison` / `strategy_comparison` side pipeline mismatch or `ablation` index/model mismatch rejected offline during `ExperimentConfig` validation.
- HTTP `429` with numeric `Retry-After` header or missing `Retry-After` header handled without losing progress; `401` triggers one transparent re-login.
- Budget cap `--max-usd` reached mid-experiment: halts cleanly before launching the next query, persists `.state.json`, and allows later resume.
- Side-scoped SSE `error` on one Arena side preserves the sibling side and persists partial snapshot; global stream error fails loudly and skips checkpointing that query so resume retries it.
- Empty or missing `conclusions.md` rejected by `publish` before calling `POST /api/v1/results`.

## 7. Acceptance Criteria
- [x] `.gitignore` ignores `experiments/**/*.pdf`, `experiments/**/runs/`, and `experiments/**/.state.json`.
- [x] `src/chunk_me/bench/schemas.py`, `src/chunk_me/bench/analysis.py`, `src/chunk_me/bench/client.py`, and `scripts/rag_bench.py` pass `ruff check .`, `ruff format --check .`, and `mypy --strict`.
- [x] `.agents/skills/rag-design/SKILL.md` and `.agents/skills/rag-run/SKILL.md` follow repository skill conventions and cover the complete human-in-the-loop workflow.
- [x] `tests/unit/test_bench_schemas.py`, `tests/unit/test_bench_analysis.py`, and `tests/unit/test_bench_client.py` pass offline via `uv run pytest -v`.
- [x] `uv run python scripts/rag_bench.py --help`, `validate`, and `dry-run` succeed offline against a sample experiment fixture.
- [x] Full `AGENTS.md` quality gates (`ruff`, `mypy`, `pytest`, `frontend npm run build`) pass cleanly.

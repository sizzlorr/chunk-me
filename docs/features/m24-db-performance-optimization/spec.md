# Feature Spec: PostgreSQL Query, Index & Storage Optimization

- **ID:** `m24`
- **Source:** [milestone-24-db-performance-optimization.md](../../plan/milestone-24-db-performance-optimization.md)
- **Branch:** `feat/m24-db-performance-optimization`
- **Date:** 2026-12-26

## 1. Objective
Eliminate PostgreSQL query bottlenecks, unused/missing indexes, unnecessary TOAST column reads, cascading `raw_table_markdown` snapshot bloat, and orphaned LangGraph checkpoint storage identified in the live Neon diagnostic while preserving 100% API and behavioral compatibility.

## 2. Scope & Non-Goals
- **In Scope:**
  - Enable `pg_stat_statements` on Neon `dev` and `production`.
  - Alembic migration `0009_db_optimization_indexes` adding `documents.has_cleaned_text` persisted generated boolean, missing FK/composite/partial indexes, partial GIN `ix_chunks_tsv_gin`, and dropping redundant/zero-scan indexes.
  - HNSW-eligible dense retrieval SQL (`ORDER BY embedding <=> CAST(:query_vec AS vector)` without `, id ASC`) plus `SET LOCAL hnsw.iterative_scan = relaxed_order`.
  - Deduplicated `websearch_to_tsquery` and `ts_rank_cd` in sparse/hybrid retrieval SQL.
  - Single-pass `MATERIALIZED` CTE + `CROSS JOIN LATERAL (VALUES ...)` rewrite of `query_arena_benchmarks`.
  - Strip `raw_table_markdown` from `RetrievalSnapshot` in `arena/tracing.py` (`arena_runs`, `benchmark_reports`, Langfuse trace outputs) while retaining it in `chunks.metadata_json`.
  - Defer heavy TOAST columns on `Document` metadata queries, `DocumentIndex` mutations (`load_only`), `DocumentFigure` caption loading, `results/builder.py`, and slice `func.left(Chunk.content, 512)` in `projection.py`.
  - Stop storing `raw_text` inside LangGraph `ProfilerState` checkpoints; clean up checkpoints on approve/dismiss/delete and periodically purge orphaned threads in `SessionCleanupWorker`.
- **Out of Scope / Non-Goals:**
  - Running Alembic `0009` directly against Neon `production` (manual deployment step).
  - Removing `raw_table_markdown` from `chunks.metadata_json` (preserves `docs/SPEC.md` and M14 chunker/indexing tests).
  - Frontend UI changes.

## 3. Functional Requirements
1. **FR-1:** Dense and hybrid retrieval queries MUST allow `pgvector` HNSW index plans and set `hnsw.iterative_scan = relaxed_order` locally per transaction to preserve recall across filtered `index_id`s.
2. **FR-2:** Sparse and hybrid retrieval queries MUST compute `websearch_to_tsquery` and `ts_rank_cd` once per leg (strict / relaxed) and return identical candidate rankings and scores.
3. **FR-3:** `query_arena_benchmarks` MUST execute in a single SQL statement returning exact parity for `total_runs`, `judged_runs`, `baseline_runs`, `prompted_runs`, `total_cost_usd`, `mode_counts`, `models`, and `strategies` across `all` / `baseline` / `prompted` filters.
4. **FR-4:** `snapshot_payload` and `retrieval_trace_output` MUST strip `raw_table_markdown` from chunk `metadata_json` copies without mutating the source `RetrievedChunk` objects or stripping other metadata keys.
5. **FR-5:** `Document.has_cleaned_text` MUST resolve safely without `MissingGreenlet` when `cleaned_raw_text` is deferred, falling back to persisted generated column `has_cleaned_text`.
6. **FR-6:** `ProfilerAgent.start_profile` MUST NOT serialize `raw_text` into LangGraph checkpoint state, and checkpoint rows MUST be deleted on approve/dismiss/delete plus periodic orphan sweeps when enabled in `lifespan.py`.

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Clean default baseline behavior and `compute_config_hash()` are completely unchanged.
- **Async / Concurrency:** Zero lazy-loading violations (`MissingGreenlet`) on async SQLAlchemy sessions.
- **Auth & Isolation:** All queries retain `is_demo IS TRUE OR session_id == :session_id` tenant scoping; demo mutations remain blocked.
- **Observability:** `pg_stat_statements` enabled on Neon `dev` and `production`; Langfuse trace outputs remain intact (minus redundant `raw_table_markdown`).
- **Stack Guardrails:** No new dependencies; `uv` exclusively; `ruff`, `mypy --strict`, `pytest`, and `npm run build` green.

## 5. API, Schema & Database Contracts
- **Backend Schemas (`src/chunk_me/schemas/`):** Unchanged.
- **API Endpoints (`src/chunk_me/api/v1/`):** Unchanged contracts; internal query deferral & checkpoint cleanup hooks added.
- **Database / Alembic (`src/chunk_me/db/models.py`, `alembic/versions/0009_db_optimization_indexes.py`):**
  - Add `documents.has_cleaned_text` persisted generated boolean column.
  - Drop: `ix_document_indexes_document_id`, `ix_document_figures_document_id`, `ix_document_figures_image_sha256`, `ix_documents_sha256`, `ix_documents_expires_at`, `ix_documents_is_demo`, `ix_arena_runs_batch_id`, `ix_benchmark_reports_is_public`, `ix_config_presets_kind`, `ix_config_presets_is_public`, `ix_config_presets_created_at`, and full `ix_chunks_tsv_gin`.
  - Create: `ix_documents_session_expires_at`, `ix_documents_is_demo_created_at`, `ix_document_indexes_active_status_created_at`, partial `ix_chunks_tsv_gin`, `ix_chunks_index_id_chunk_index_embedded`, `ix_arena_runs_index_a_id`, `ix_arena_runs_index_b_id`, `ix_arena_runs_doc_session_created`, `ix_benchmark_reports_public_created`, `ix_config_presets_kind_public_updated`.
- **Frontend Types & UI:** Unchanged.

## 6. Edge Cases & Failure Modes
- `documents.cleaned_raw_text` deferred on Postgres -> `Document.has_cleaned_text` reads `has_cleaned_text_flag`.
- `Document` constructed in memory in unit tests without DB flush -> `Document.has_cleaned_text` checks `cleaned_raw_text` first.
- `suggest_document_questions` requires `doc.raw_text` -> passes `include_raw_text=True` to `_load_accessible_document`.
- `delete_checkpoint_threads` / `purge_orphaned_checkpoints` called before LangGraph initializes checkpoint tables -> checks `to_regclass('public.checkpoints') IS NOT NULL` first and safely returns `0`.
- `query_arena_benchmarks` with zero matching runs -> still returns a single `'overview'` row with zero counts and empty leaderboards.

## 7. Acceptance Criteria
- [ ] `pg_stat_statements` enabled on both Neon `dev` and `production`.
- [ ] Alembic `0009` upgrades and downgrades cleanly against local/dev Postgres.
- [ ] All unit & integration tests pass with zero regressions and new M24 tests cover every optimization.
- [ ] `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, and `cd frontend && npm run build` all pass.

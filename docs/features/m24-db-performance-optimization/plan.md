# Implementation Plan: PostgreSQL Query, Index & Storage Optimization

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m24-db-performance-optimization`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `db/` & `alembic/` | `src/chunk_me/db/models.py`, `alembic/versions/0009_db_optimization_indexes.py` | Generated `has_cleaned_text` column, FK/composite/partial indexes, drop redundant/unused indexes |
| `services/retrieval/` | `src/chunk_me/services/retrieval/sql.py`, `src/chunk_me/services/retrieval/service.py` | HNSW-eligible dense `ORDER BY`, `SET LOCAL hnsw.iterative_scan = relaxed_order`, deduplicated sparse `tsquery`/`ts_rank_cd` |
| `services/arena/` | `src/chunk_me/services/arena/benchmarks.py`, `src/chunk_me/services/arena/tracing.py` | Single-pass `MATERIALIZED` CTE + `LATERAL` benchmark SQL; strip `raw_table_markdown` from snapshots |
| `api/v1/`, `services/` | `src/chunk_me/api/v1/documents.py`, `src/chunk_me/api/v1/indexes.py`, `src/chunk_me/services/indexing.py`, `src/chunk_me/services/results/builder.py`, `src/chunk_me/services/projection.py` | Defer heavy TOAST columns, `load_only` on index mutations, defer figure `image_bytes`, `LEFT(content, 512)` in projection |
| `agents/`, `core/`, `lifespan.py` | `src/chunk_me/agents/profiler.py`, `src/chunk_me/core/cleanup.py`, `src/chunk_me/lifespan.py` | Stop storing `raw_text` in checkpoints; delete checkpoint threads on approve/dismiss/delete and purge orphans periodically |
| `tests/` | `tests/unit/test_db_optimization.py`, integration checks | Unit & Postgres integration coverage |

## 2. Ordered Implementation Checklist
- [x] **1.** Create branch `feat/m24-db-performance-optimization` and enable `pg_stat_statements` on Neon `dev` and `production`.
- [x] **2.** Draft milestone blueprint and feature `spec.md` / `plan.md`, update `docs/PLAN.md`.
- [x] **3.** Update `src/chunk_me/db/models.py` with `has_cleaned_text_flag` generated column and optimized index definitions.
- [x] **4.** Create `alembic/versions/0009_db_optimization_indexes.py` matching `models.py` verbatim with full `downgrade()`.
- [x] **5.** Refactor `src/chunk_me/services/retrieval/sql.py` and set `hnsw.iterative_scan = relaxed_order` in `src/chunk_me/services/retrieval/service.py`.
- [x] **6.** Rewrite `src/chunk_me/services/arena/benchmarks.py` as a single-pass CTE + `LATERAL` query.
- [x] **7.** Strip `raw_table_markdown` from `RetrievalSnapshot` in `src/chunk_me/services/arena/tracing.py`.
- [x] **8.** Defer TOAST columns in `documents.py`, `indexes.py`, `indexing.py`, `results/builder.py`, and slice `content` in `projection.py`.
- [x] **9.** Remove `raw_text` from LangGraph `ProfilerState` in `src/chunk_me/agents/profiler.py` and add checkpoint deletion & orphan sweep in `src/chunk_me/core/cleanup.py`, `src/chunk_me/lifespan.py`, and `src/chunk_me/api/v1/documents.py`.
- [x] **10.** Add unit tests in `tests/unit/test_db_optimization.py` and integration test `tests/integration/test_db_optimization_db.py`, verify `alembic upgrade head` + `EXPLAIN (ANALYZE, BUFFERS)`.
- [x] **11.** Run `ruff check`, `ruff format --check`, `mypy .`, `pytest`, and `cd frontend && npm run build`, tick all items `[x]`, and commit on `feat/m24-db-performance-optimization`.

## 3. Verification Commands
- `uv run alembic upgrade head`
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- Async SQLAlchemy `MissingGreenlet` when `cleaned_raw_text` is deferred -> mitigated via `has_cleaned_text_flag` computed column and `inspect(self).unloaded` guard.
- `tests/unit/test_documents_api.py`, `tests/unit/test_projection.py`, and `tests/unit/test_cleanup.py` use minimal fake sessions -> keep compatible query shapes (`selectinload(...).load_only(...)`, keep `count_stmt`, gate `purge_checkpoints=False` by default in `SessionCleanupWorker`).
- Do not run Alembic `0009` directly against Neon `production`.

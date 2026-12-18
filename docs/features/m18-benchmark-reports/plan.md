# Implementation Plan: Persisted Benchmark Reports, `/api/v1/results` API & `/results/{id}` Analytics UI

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m18-benchmark-reports`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `db/` & `alembic/` | `alembic/versions/0004_benchmark_reports.py`, `src/chunk_me/db/models.py`, `src/chunk_me/db/__init__.py` | `benchmark_reports` table & `BenchmarkReport` ORM model (TTL-independent) |
| `core/` | `src/chunk_me/core/security.py` | `get_optional_session` optional Bearer JWT dependency |
| `schemas/` | `src/chunk_me/schemas/results.py`, `src/chunk_me/schemas/__init__.py` | Pydantic v2 contracts, slug validation, payload bounds & failure taxonomy schemas |
| `services/` | `src/chunk_me/services/results.py` | Snapshot builder, 5-bucket failure classifier, slug resolution & CRUD/visibility rules |
| `api/v1/` & `main.py` | `src/chunk_me/api/v1/results.py`, `src/chunk_me/api/v1/router.py`, `src/chunk_me/main.py` | `/api/v1/results` routes, 10 MB body guard, route-aware SEO meta & SPA fallback |
| `frontend/src/` | `frontend/src/api/types.ts`, `frontend/src/api/client.ts`, `frontend/src/App.tsx`, `frontend/src/components/results/*`, `frontend/src/components/WorkbenchShell.tsx`, `frontend/src/components/center-pane/*` | Strict TS types, optional-auth client, parser, 3 new charts, `/results` & `/results/:id` UI, Save/Publish modal |
| `tests/` | `tests/unit/test_results_api.py`, `tests/integration/test_results_db.py` | Unit tests (slug, taxonomy, permissions, SEO) & Postgres integration tests (persistence, TTL immunity) |

## 2. Ordered Implementation Checklist
- [x] **1.** Draft committed `spec.md` and `plan.md` (`docs/features/m18-benchmark-reports/spec.md`, `docs/features/m18-benchmark-reports/plan.md`)
- [x] **2.** Add `benchmark_reports` migration & `BenchmarkReport` SQLAlchemy 2.0 model and run `alembic upgrade head` (`alembic/versions/0004_benchmark_reports.py`, `src/chunk_me/db/models.py`, `src/chunk_me/db/__init__.py`)
- [x] **3.** Add `get_optional_session` dependency (`src/chunk_me/core/security.py`)
- [x] **4.** Implement `results` Pydantic v2 schemas (`src/chunk_me/schemas/results.py`, `src/chunk_me/schemas/__init__.py`)
- [x] **5.** Implement `results` service layer with snapshot builder, 5-bucket failure classifier, slug generator & CRUD (`src/chunk_me/services/results.py`)
- [x] **6.** Implement `/api/v1/results` router and mount in v1 API router + update `main.py` SEO/size guards (`src/chunk_me/api/v1/results.py`, `src/chunk_me/api/v1/router.py`, `src/chunk_me/main.py`)
- [x] **7.** Update frontend `types.ts` and `client.ts` with optional-auth read support (`frontend/src/api/types.ts`, `frontend/src/api/client.ts`)
- [x] **8.** Update `parseResultsJson.ts`, `ResultsCharts.tsx`, `App.tsx`, and `ResultsReportPage.tsx` for `/results` directory, `/results/:id` detail view, 3 new charts, and chunk/near-miss drill-down (`frontend/src/App.tsx`, `frontend/src/components/results/*`)
- [x] **9.** Wire Save / Publish Report modal into `WorkbenchShell.tsx`, `BatchRunnerPanel.tsx`, `BatchScorecard.tsx`, and `CenterArenaPane.tsx` (`frontend/src/components/WorkbenchShell.tsx`, `frontend/src/components/center-pane/*`)
- [x] **10.** Add comprehensive unit and PostgreSQL integration tests (`tests/unit/test_results_api.py`, `tests/integration/test_results_db.py`)
- [x] **11.** Run all quality gates (`ruff check`, `ruff format --check`, `mypy --strict`, `pytest`, `npm run build`), mark all plan items complete, and commit on `feat/m18-benchmark-reports`

## 3. Verification Commands
- `uv run alembic upgrade head`
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest -v`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- Ensure `BenchmarkReport` has no foreign key constraints to `documents` or `arena_runs` so TTL cleanup never cascades to saved reports.
- Explicitly update `report.updated_at = datetime.now(tz=UTC)` on `PATCH` updates so asyncpg reflects changes immediately.
- Handle expired JWT tokens gracefully on public `/results` and `/results/:id` pages via `apiFetchOptionalAuth`.
- Preserve backward compatibility in `parseResultsJson.ts` for legacy Langfuse JSON arrays and Batch Scorecard JSON files.

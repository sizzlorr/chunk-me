# Feature Spec: Persisted Benchmark Reports, `/api/v1/results` API & `/results/{id}` Analytics UI

- **ID:** `m18`
- **Source:** [docs/plan/milestone-18-benchmark-reports.md](../../plan/milestone-18-benchmark-reports.md)
- **Branch:** `feat/m18-benchmark-reports`
- **Date:** 2026-12-18

## 1. Objective
Persist self-contained RAG benchmark reports (Arena runs, retrieval snapshots, near-miss chunks, stage latency & cost telemetry, LLM-as-a-Judge scores, deterministic 5-bucket failure taxonomy, and Markdown conclusions) in PostgreSQL so experiments survive temporary upload TTL cleanups, expose a CRUD API under `/api/v1/results` with UUID or readable slug lookup and role-based publishing permissions, extend `/results` with a Saved Reports directory and `/results/{id}` dynamic analytics UI, and add an opt-in **Save / Publish Report** flow in the Arena Batch Runner.

## 2. Scope & Non-Goals
- **In Scope:**
  - `benchmark_reports` PostgreSQL table via Alembic migration `0004_benchmark_reports.py` and SQLAlchemy 2.0 `BenchmarkReport` ORM model (no cascading foreign keys to `documents` or `arena_runs`).
  - Optional Bearer JWT authentication helper `get_optional_session` for public-or-owner read access.
  - Strict Pydantic v2 schemas (`src/chunk_me/schemas/results.py`) including `BenchmarkReportPayload` (`schema_version: 1`), slug validation, 10 MiB payload limit, and 5-bucket `FailureTaxonomySummary`.
  - Service layer (`src/chunk_me/services/results.py`) for snapshot construction from `arena_run_ids` or validated payloads, deterministic 5-bucket failure classification, slug generation/collision handling, and permission-scoped CRUD.
  - FastAPI endpoints (`POST/GET/PATCH/DELETE /api/v1/results`) and route-aware SEO meta / SPA fallback updates in `src/chunk_me/main.py`.
  - Strict TypeScript type parity (`frontend/src/api/types.ts`), optional-auth API client (`frontend/src/api/client.ts`), native payload parsing with full legacy Langfuse & Batch Scorecard compatibility (`parseResultsJson.ts`), 3 new analytics charts (`StageLatencyChart`, `QualityCostParetoChart`, `FailureTaxonomyChart`), `/results` saved directory + `/results/:id` dynamic detail page with chunk/near-miss drill-down & owner edit/delete controls (`ResultsReportPage.tsx`), and **Save / Publish Report** modal in `BatchRunnerPanel` / `BatchScorecard` / `CenterArenaPane`.
  - Unit and PostgreSQL integration test suites (`tests/unit/test_results_api.py`, `tests/integration/test_results_db.py`).
- **Out of Scope / Non-Goals:**
  - CLI benchmark runner `scripts/rag_bench.py` and `rag-design` / `rag-run` skills (deferred to Milestone 19).
  - Adding new Python or npm dependencies.
  - Modifying `docs/DEV_LOG.md` during feature kickoff (deferred to `ship`).

## 3. Functional Requirements
1. **FR-1 (Self-Contained Persistence & TTL Immunity):** `benchmark_reports` stores a self-contained JSONB snapshot (`payload_json`), metadata (`experiment_meta`), and Markdown conclusions (`conclusions_md`) with no `ON DELETE CASCADE` foreign keys to `documents` or `arena_runs`, ensuring `SessionCleanupWorker` never deletes saved reports when temporary uploads expire.
2. **FR-2 (Slug & UUID Resolution):** Slugs enforce `^[a-z0-9][a-z0-9-]{2,79}$` and reject reserved segments (`new`, `data`, `api`, `assets`, `edit`, `compare`). When omitted on creation, a unique slug is auto-generated from `title`. Lookups accept either UUID or slug.
3. **FR-3 (Role-Based Visibility & Permissions):**
   - `GET /api/v1/results` and `GET /api/v1/results/{id_or_slug}` accept optional Bearer JWT. Unauthenticated callers see `is_public=True` only; authenticated callers see `is_public=True OR session_id == current_session.session_id` (plus admin access). Non-owner reads of private reports return `HTTP 404` to avoid existence leakage.
   - `POST /api/v1/results` requires authentication. Only `admin` may set `is_public=True` (`demo` receives `HTTP 403`). Accepts either `arena_run_ids` (server builds snapshot from session-accessible `ArenaRun` rows) or a validated `payload` (`<= 10 MB`).
   - `PATCH` and `DELETE /api/v1/results/{id_or_slug}` require owner (`report.session_id == session.session_id`) or `admin`; only `admin` may flip `is_public` to `True`.
4. **FR-4 (Deterministic 5-Bucket Failure Taxonomy):** Classify every failed or low-scoring run side deterministically across `reranker_demotion`, `cutoff_miss`, `retrieval_or_chunking_miss`, `synthesis_or_citation_error`, and `abstention_error`, keeping Answerable Quality separate from Abstention Accuracy.
5. **FR-5 (Analytics UI & Backward Compatibility):** `/results` displays both the Saved Reports directory and the existing `/data/results.json` showcase + drag-and-drop JSON loader. `/results/{id}` renders `conclusions_md` via `safeMarkdown.tsx`, Failure Taxonomy summary, all 7 charts (existing 4 + Stage Latency, Quality-Cost Pareto, Failure Taxonomy), expandable per-query chunk & near-miss drill-down, clickable Langfuse trace links, and owner/admin Edit/Delete controls.
6. **FR-6 (Batch Runner Save / Publish Action):** `BatchRunnerPanel` and `BatchScorecard` expose an optional **Save / Publish Report** trigger after batch runs complete, opening a modal wired to `POST /api/v1/results` (defaulting `is_public=False` for `demo`, toggleable for `admin`).

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Persisting benchmark reports is strictly opt-in (triggered explicitly via `POST /api/v1/results` or the Batch Runner **Save / Publish Report** button). Default document ingestion, chunking, retrieval, and Arena baseline execution remain completely unchanged.
- **Async / Concurrency:** All PostgreSQL queries use SQLAlchemy 2.0 async `AsyncSession` and `select()`. No blocking I/O inside `async def` handlers.
- **Auth & Isolation:** Signed Bearer JWT (`Authorization: Bearer <token>`), zero cookie auth, `ALLOW_IFRAME_EMBEDDING` preserved, session scoping enforced on `ArenaRun` and private `BenchmarkReport` queries, `safeMarkdown.tsx` protections preserved (`skipHtml`, URL protocol allowlist, blocked image beacons).
- **Observability:** Preserves `langfuse_trace_id` and resolves `langfuse_trace_url` via `ObservabilityClient` / `build_langfuse_trace_url` with graceful no-op fallback when Langfuse is unconfigured.
- **Stack Guardrails:** Zero new backend or frontend dependencies; no `litellm`, `torch`, `sentence-transformers`, `EventSource`, cookie auth, or `os.environ` in app logic.

## 5. API, Schema & Database Contracts
- **Backend Schemas (`src/chunk_me/schemas/results.py`):** `FailureBucketName`, `FailureTaxonomyCounts`, `FailureTaxonomySummary`, `BenchmarkReportRunEntry`, `BenchmarkReportPayload`, `BenchmarkReportRunTag`, `BenchmarkReportCreate`, `BenchmarkReportUpdate`, `BenchmarkReportSummary`, `BenchmarkReportDetail`.
- **API Endpoints (`src/chunk_me/api/v1/results.py`):** `GET /api/v1/results`, `GET /api/v1/results/{id_or_slug}`, `POST /api/v1/results`, `PATCH /api/v1/results/{id_or_slug}`, `DELETE /api/v1/results/{id_or_slug}`.
- **Database / Alembic (`src/chunk_me/db/models.py`, `alembic/versions/0004_benchmark_reports.py`):** `BenchmarkReport` mapped table `benchmark_reports` with unique index on `slug` and indexes on `session_id`, `is_public`, `created_at`.
- **Frontend Types & UI (`frontend/src/api/types.ts`, `frontend/src/api/client.ts`, `frontend/src/App.tsx`, `frontend/src/components/results/*`, `frontend/src/components/center-pane/*`):** Mirror all Pydantic schemas strictly in `types.ts`, handle optional auth cleanly on public reads, support `/results` and `/results/:id`, and render new charts + drill-down + Save/Publish modal.

## 6. Edge Cases & Failure Modes
- Expired JWT stored in browser `sessionStorage` when loading a public `/results` or `/results/:id` page -> `apiFetchOptionalAuth` clears stale auth and retries anonymously so public reports still load.
- Non-owner requesting a private report via `GET`, `PATCH`, or `DELETE` -> returns `HTTP 404` to prevent existence leakage; non-owner `demo` requesting `PATCH`/`DELETE` on a `public` report -> returns `HTTP 403`.
- Missing or cross-session `arena_run_ids` on `POST /api/v1/results` -> returns `HTTP 404`.
- Duplicate requested `slug` -> returns `HTTP 409 Conflict`.
- Payload > 10 MiB -> rejected via middleware `Content-Length` pre-check (`413`) and schema/service byte-size check (`422`/`413`).
- Legacy Langfuse export arrays and Batch Scorecard JSON files without `retrieval_a`/`retrieval_b` -> continue parsing and rendering cleanly without crashing new charts or drill-down panels.

## 7. Acceptance Criteria
- [x] Alembic migration `0004_benchmark_reports` applies cleanly via `uv run alembic upgrade head`.
- [x] `/api/v1/results` CRUD, slug/UUID lookup, and admin/demo permissions pass unit and PostgreSQL integration tests.
- [x] Saved `BenchmarkReport` rows survive `purge_expired_session_documents` TTL deletion of their source `Document` and `ArenaRun` rows.
- [x] `/results` directory, `/results/:id` dynamic report view (conclusions, 7 charts, chunk/near-miss drill-down, edit/delete), and Batch Runner Save/Publish modal build cleanly with zero TypeScript errors.
- [x] `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, and `cd frontend && npm run build` all pass.

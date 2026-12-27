# Feature Spec: Test Suite Optimization & Dead `sse_demo` Removal

- **ID:** `m25`
- **Source:** GitHub Issue [#16](https://github.com/sizzlorr/chunk-me/issues/16) & [docs/plan/milestone-25-test-suite-optimization.md](../../plan/milestone-25-test-suite-optimization.md)
- **Branch:** `feat/m25-test-suite-optimization`
- **Date:** 2026-12-27

## 1. Objective
Significantly reduce test suite runtime (~69s -> ~30–36s total; ~13s -> ~5–6s unit) and maintenance bloat (~25.6k LOC -> ~20–21k LOC) with zero loss of behavioral, security, or contract coverage, fix 4 real test bugs/hazards found during audit, and remove the dead Milestone 1 `sse_demo` route and its tests.

## 2. Scope & Non-Goals
- **In Scope:**
  - Delete `src/chunk_me/api/v1/sse_demo.py` and `tests/unit/test_sse_demo.py`, remove `include_demo_routes` parameter from `build_api_v1_router()`, and update `test_rate_limit.py`, `test_static_serving.py`, and `test_health.py`.
  - Phase 1: `tests/integration/conftest.py` (session-scoped engine/loop, prod safety guard, checkpoint setup, cleanup & shared helpers), in-process `test_agent_hooks.py`, lazy `deepeval` import, eliminate real sleeps, shrink oversized test inputs, fix tautological hash tests in `test_chunking_schemas.py`.
  - Phase 2: High-confidence deletes, merges, and parametrization across unit and integration tests.
  - Phase 3: Shared fixture consolidation (`tests/conftest.py`, `arena_fixtures.py`, `evaluator_fixtures.py`, `reranker_fixtures.py`, `bench_fixtures.py`) and replacing `_InMemoryReportStore` in `test_results_api.py` with tests exercising real `src/chunk_me/services/results/repository.py`.
- **Out of Scope / Non-Goals:**
  - No changes to production RAG pipeline logic, `config_hash` calculation, API response shapes (other than removing unused `/api/v1/sse/demo`), or database schema/migrations.
  - Do not edit `docs/DEV_LOG.md` (deferred to `ship`).
  - No frontend code changes required (zero frontend references to `/api/v1/sse/demo`).

## 3. Functional Requirements
1. **FR-1:** Remove `/api/v1/sse/demo` route, router flag `include_demo_routes`, and `tests/unit/test_sse_demo.py`; keep rate-limit and GZip-skips-SSE test coverage via tiny test-only routes.
2. **FR-2:** Share one session-scoped async Postgres engine and Redis client across `tests/integration/` using `loop_scope="session"`, guard against accidental `APP_ENV=production` execution, idempotently initialize LangGraph checkpoint tables, and reuse `track_document_cleanup`.
3. **FR-3:** Execute `.agents/hooks/*.py` entry functions in-process inside `tests/unit/test_agent_hooks.py`, keeping a minimal CLI subprocess smoke test.
4. **FR-4:** Lazy-import `deepeval` inside `tests/evals/test_rag_golden.py` so default `uv run pytest` collection does not load `deepeval`.
5. **FR-5:** Replace wall-clock `asyncio.sleep` waits with `asyncio.Event` barriers or `asyncio.sleep(0)` (and halve Redis expiry window from 2s to 1s).
6. **FR-6:** Fix tautological M14/M15 hash tests in `test_chunking_schemas.py` by asserting hardcoded pre-M14 canonical JSON SHA-256 digests.
7. **FR-7:** Delete verified duplicate/brittle/dead tests and merge/parametrize overlapping suites while keeping every security, auth, isolation, and domain invariant test.
8. **FR-8:** Consolidate duplicated fixtures/spies/stubs/factories across `tests/conftest.py` and `tests/unit/*_fixtures.py`, and replace `_InMemoryReportStore` in `test_results_api.py` with tests covering real `src/chunk_me/services/results/repository.py`.

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Production defaults and `config_hash` semantics are completely untouched.
- **Async / Concurrency:** All session-scoped async fixtures use `loop_scope="session"` and all 8 integration modules use `pytestmark = pytest.mark.asyncio(loop_scope="session")`.
- **Auth & Isolation:** All 401/403/404/demo-immutability/session-isolation tests remain intact.
- **Observability:** Langfuse spy helpers preserve all tracing assertions (`obs_type`, `name`, `model`, `usage_details`, `cost_details`, `completion_start_time`, `level`, `status_message`).
- **Stack Guardrails:** No `# noqa`, `@pytest.mark.skip`, `@pytest.mark.skipif`, bare `except: pass`, or `os.environ` in `src/chunk_me/`.

## 5. API, Schema & Database Contracts
- **Removed Endpoint:** `GET /api/v1/sse/demo` (Milestone 1 PoC, previously disabled in production, zero frontend/prod callers).
- **Database / Alembic:** Zero changes.
- **Frontend:** Zero changes.

## 6. Edge Cases & Failure Modes
- Local Postgres/Redis unavailable -> session fixtures call runtime `pytest.skip(...)` locally and `pytest.fail(...)` when `CI=true`.
- `APP_ENV=production` in env/`.env` without explicit `TEST_DATABASE_URL`/`TEST_REDIS_URL` -> integration fixtures refuse to run.
- `psycopg` checkpoint setup in `test_profiler_postgres.py` + `test_db_optimization_db.py` -> ensure `loop_scope="session"` avoids cross-loop errors and `ensure_checkpoint_tables` avoids order-dependent skips.
- `results` repository tests -> if real SQL behavior reveals any bug in `src/chunk_me/services/results/repository.py`, pause and report instead of silently patching production logic.

## 7. Acceptance Criteria
- [x] `src/chunk_me/api/v1/sse_demo.py` and `tests/unit/test_sse_demo.py` removed with zero broken references.
- [x] `tests/integration/conftest.py` provides shared session-scoped engine/Redis/checkpoint setup/cleanup and prod safety guard.
- [x] `test_agent_hooks.py` runs in-process (<0.5s) with CLI smoke coverage intact.
- [x] `deepeval` is lazy-imported in `test_rag_golden.py`.
- [x] Real sleeps removed (except halved Redis TTL window) and tautological hash tests fixed.
- [x] Redundant tests removed/merged and shared fixtures consolidated across `tests/`.
- [x] `test_results_api.py` tests real `results` repository logic instead of `_InMemoryReportStore`.
- [x] All quality gates pass: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, `cd frontend && npm run build`.

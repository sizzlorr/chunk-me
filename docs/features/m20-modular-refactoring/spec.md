# Feature Spec: Codebase Modular Refactoring

- **ID:** `m20`
- **Source:** [docs/plan/milestone-20-modular-refactoring.md](../../plan/milestone-20-modular-refactoring.md)
- **Branch:** `feat/m20-modular-refactoring`
- **Date:** 2026-12-21

## 1. Objective
Decompose the 18 oversized (>600 lines) backend services, application boot/middleware/SPA wiring, frontend results/workbench modules, and unit test suites into focused, acyclic, single-responsibility modules without changing runtime behavior, HTTP/SSE contracts, PostgreSQL schemas, or Baseline-First RAG invariants.

## 2. Scope & Non-Goals
- **In Scope (18 active targets across Phases 20A–20D):**
  - **Phase 20A — Frontend Results Pure-Module Wins:**
    - `frontend/src/components/results/parseResultsJson.ts` (1,270L) -> `parser/*` + barrel
    - `frontend/src/components/results/ResultsCharts.tsx` (1,122L) -> `charts/*` + barrel
    - `frontend/src/components/results/ResultsReportPage.tsx` (1,034L) -> `useResultsReportLoader.ts`, `ReportHeaderActions.tsx`, `ReportKpiStrip.tsx` + thin container
  - **Phase 20B — Backend Services Packages & App Boot:**
    - `src/chunk_me/services/evaluator.py` (907L) -> `core/sanitization.py` + `services/evaluator/{prompts,citations,evaluator,__init__}.py`
    - `src/chunk_me/services/arena.py` (1,570L) -> `services/arena/{prompts,tracing,repository,streaming,service,__init__}.py`
    - `src/chunk_me/services/retrieval.py` (1,340L) -> `services/retrieval/{sql,hydration,rerank_stage,service,__init__}.py`
    - `src/chunk_me/services/analyzer.py` (990L) -> `services/analyzer/{code_detection,scanner,calibration,analyzer,__init__}.py`
    - `src/chunk_me/services/results.py` (851L) -> `services/results/{errors,taxonomy,builder,repository,__init__}.py`
    - `src/chunk_me/main.py` (791L) -> `src/chunk_me/{lifespan,middleware,spa}.py` + thin `main.py`
  - **Phase 20C — Frontend Workbench Panes:**
    - `frontend/src/components/center-pane/CenterArenaPane.tsx` (1,884L) -> `useSuggestedQuestions.ts`, `useBatchExecution.ts`, `useArenaConfig.ts`, `useArenaHistory.ts`, `SuggestedQuestionsBar.tsx`, `ArenaHistoryList.tsx` + thin container
    - `frontend/src/components/center-pane/PipelineConfigDrawer.tsx` (1,587L) -> `pipeline-config/{FormPrimitives,RetrievalSettingsSection,GenerationSettingsSection,PipelineSettingsPanel,ModeSetupSection}.tsx` + thin drawer shell
    - `frontend/src/components/left-pane/StrategyForm.tsx` (1,113L) -> `strategy-form/{validation.ts,StrategySpecificFields.tsx,PreprocessingFields.tsx}` + thin shell
    - `frontend/src/components/center-pane/BatchRunnerPanel.tsx` (667L) -> `batch-runner/{batchImport.ts,BatchQueueEditor.tsx,BatchExecutionProgress.tsx}` + thin shell/barrel
    - `frontend/src/components/left-pane/LeftPane.tsx` (675L) -> `useLeftPaneDocuments.ts`, `HitlApprovalCard.tsx` + thin container
  - **Phase 20D — Oversized Unit Test Suites:**
    - `tests/unit/test_arena.py` (3,190L) -> `arena_fixtures.py`, `test_arena_schemas.py`, `test_arena_api.py`, `test_arena_retry_side.py`, `test_arena_streaming.py`, `test_arena_eval_streaming.py`, `test_arena_tracing_spans.py`, `test_arena_tracing_config.py`, `test_openrouter_provider.py`
    - `tests/unit/test_evaluator.py` (1,527L) -> `evaluator_fixtures.py`, `test_evaluator_citations.py`, `test_evaluator_judge.py`, `test_langfuse_observability.py` (plus OpenRouter tests moved into `test_openrouter_provider.py`)
    - `tests/unit/test_bench_client.py` (1,229L) -> `bench_fixtures.py`, `test_bench_estimator.py`, `test_bench_sse.py`, `test_bench_runner.py`, `test_bench_client.py`
    - `tests/unit/test_llm_reranker.py` (792L) -> `reranker_fixtures.py`, `test_llm_reranker.py`, `test_retrieval_rerank_integration.py`
- **Out of Scope / Explicitly Kept As-Is / Deferred (>600L):**
  - 6 blueprint-deferred cohesive files:
    - `src/chunk_me/bench/schemas.py` (843L)
    - `tests/unit/test_results_api.py` (865L)
    - `tests/unit/test_documents_api.py` (896L)
    - `tests/unit/test_hydration.py` (652L)
    - `.agents/skills/env-status/scripts/env_status.py` (648L)
    - `src/chunk_me/bench/client.py` (616L)
  - 3 newly >600L files confirmed as deferred (strict 18-target scope):
    - `src/chunk_me/services/table_compressor.py` (759L)
    - `frontend/src/api/types.ts` (645L)
    - `frontend/src/components/results/ReportConclusionsCard.tsx` (618L)
  - 3 non-code / generated files: `uv.lock`, `frontend/package-lock.json`, `docs/DEV_LOG.md`.
  - Adding dependencies, changing DB schemas/Alembic migrations, altering runtime behavior, or modifying `docs/DEV_LOG.md` / `docs/PLAN.md` (deferred to `ship`).

## 3. Functional Requirements
1. **FR-1 (Zero Behavior Drift):** All HTTP endpoints, SSE frame payloads, DB queries, Langfuse traces/spans, UI layouts, DOM orders, and error messages remain behaviorally identical.
2. **FR-2 (Backward-Compatible Re-Exports):**
   - Python packages (`services/{arena,retrieval,analyzer,evaluator,results}/__init__.py`) declare explicit `__all__` lists compatible with `mypy --strict` (`no_implicit_reexport = true`), including private symbols imported by tests (`_SingleSideJudgeOutput`, `_SINGLE_SIDE_JUDGE_PROMPT`, `_build_single_side_prompt`, `_enrich_experiment_meta`).
   - `services/evaluator/__init__.py` re-exports `sanitize_fallback_reason` while canonical definition moves to `src/chunk_me/core/sanitization.py`.
   - `src/chunk_me/main.py` re-exports `_LazyCheckpointerInitializer` explicitly (`from chunk_me.lifespan import LazyCheckpointerInitializer as _LazyCheckpointerInitializer`) and preserves lazy `__getattr__("app")` (`"app" not in vars(chunk_me.main)`).
   - `HybridRetrievalService` preserves subclassable hook methods (`_load_authorized_index`, `_execute_retrieval_query`, `_fetch_parents`) and `ArenaService` preserves `load_accessible_run`.
   - Frontend barrels preserve all public value and `export type` exports on `parseResultsJson.ts`, `ResultsCharts.tsx`, `BatchRunnerPanel.tsx`, `StrategyForm.tsx`, and `CenterArenaPane.tsx` (`ArenaOpenDrawer`).
3. **FR-3 (Acyclic Module Graphs):** Pure helpers, regexes, SQL constants, prompts, types, and exception classes sit at leaves; orchestrators and UI containers compose them with zero circular imports.
4. **FR-4 (Module Size Target):** Every refactored file and every newly created module stays `<= 600` lines.
5. **FR-5 (Test Parity):** Total pytest passed test count after Phase 20D matches the pre-refactor baseline exactly, with zero dropped tests.

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Zero changes to default baseline paths, `config_hash` calculations, or opt-in RAG toggles.
- **Async / Concurrency:** Preserve all `asyncio.to_thread`, `asyncio.Semaphore`, `asyncio.TaskGroup`, timeout, and `tenacity` retry behavior unchanged.
- **Auth & Isolation:** Preserve Bearer JWT auth, `is_demo=True OR session_id == current_session.session_id` scoping, and read-only demo protection unchanged.
- **Middleware LIFO Order (`src/chunk_me/main.py`):** Exact Starlette registration order in `create_app()`: `PostBodyLimitMiddleware` -> `CORSMiddleware` -> `GZipMiddleware` -> HTTP `request_context_and_security_headers` outermost.
- **Observability:** Preserve Langfuse trace/span helpers and typed no-op fallbacks unchanged.
- **Stack Guardrails:** Zero new dependencies; no `litellm`, `torch`, `sentence-transformers`, `EventSource`, cookie auth, or `os.environ`.

## 5. API, Schema & Database Contracts
- **Backend Schemas (`src/chunk_me/schemas/`):** Unchanged.
- **API Endpoints (`src/chunk_me/api/v1/`):** Unchanged (except `documents.py` import path for `sanitize_fallback_reason`).
- **Database / Alembic:** Zero schema or migration changes.
- **Frontend Types & UI (`frontend/src/api/types.ts`):** Unchanged.

## 6. Edge Cases & Failure Modes
- Circular dependency trap in `parseResultsJson.ts`: `formatParsers.ts` returns intermediate parsed payloads instead of calling `finalizeDataset`; `aggregate.ts` calls `finalizeDataset`.
- `isolatedModules: true` requires `export type { ... }` for type-only barrel re-exports.
- `useResultsReportLoader` must not cause an infinite `useEffect` loop from unstable reset callbacks.
- `BatchRunnerPanel` must keep `draftText`, `lastParsedKeyRef`, and the sync `useEffect` in the panel shell (not inside the conditionally unmounted `BatchQueueEditor`).
- `PipelineConfigDrawer` must keep `drawerRef` on the outer `<div>` so capture-phase `Escape` detection continues inspecting child `[role="listbox"]` elements.
- `uv run mypy .` checks `tests/` under `--strict`, so all `tests/unit/*_fixtures.py` and split test modules require full typing.

## 7. Acceptance Criteria
- [x] All 18 target files decomposed into focused modules `<= 600` lines each.
- [x] Zero behavior drift, zero new dependencies, zero Alembic/schema changes.
- [x] `uv run ruff check .` passes cleanly.
- [x] `uv run ruff format --check .` passes cleanly.
- [x] `uv run mypy .` passes cleanly.
- [x] `uv run pytest` passes cleanly with exact baseline test count.
- [x] `cd frontend && npm run build` passes cleanly.

← [Master Plan](../PLAN.md) · [Prev: M19](milestone-19-cli-rag-bench.md) · [Next: M21](milestone-21-frontend-tests-proxy-observability.md)

# Milestone 20: Codebase Modular Refactoring — Decompose Oversized (>600L) Modules

### Goal & Scope
Decompose all oversized monolithic backend services, application boot/middleware/SPA wiring, frontend components/utilities, and unit test suites (>600 lines) into focused, acyclic, single-responsibility modules without changing runtime behavior, HTTP/SSE contracts, PostgreSQL schemas, or Baseline-First RAG invariants.

A full repository audit of all 27 git-tracked files exceeding 600 lines identified:
- **3 non-code / generated files** excluded from refactoring: `uv.lock` (4,491L), `frontend/package-lock.json` (4,063L), and `docs/DEV_LOG.md` (875L).
- **18 active refactor targets** across backend services/boot, frontend results & workbench panes, and oversized unit test suites.
- **6 explicitly kept / deferred cohesive files** where splitting would add boilerplate or break standalone execution without meaningful architectural gain.

The Milestone 19 decomposition of `src/chunk_me/bench/client.py` (1,075 lines -> `errors.py`, `estimator.py`, `sse.py`, `runner.py`, and `client.py`) serves as the reference pattern for preserving backward-compatible re-exports while isolating pure offline logic, protocol parsing, persistence, and transport orchestration.

### Dependencies & Guardrails
- **Zero new dependencies & zero schema changes:** No additions to `pyproject.toml` or `frontend/package.json`, and no Alembic migrations.
- **Backward-compatible re-exports:**
  - Convert monolithic Python modules (`services/<name>.py`) into packages (`services/<name>/__init__.py`).
  - Preserve `_LazyCheckpointerInitializer` in `src/chunk_me/main.py` (imported by `tests/unit/test_profiler_agent.py`).
  - Preserve barrel exports on frontend split targets (`parseResultsJson.ts`, `ResultsCharts.tsx`, and `BatchRunnerPanel.tsx` for `MAX_BATCH_QUERIES`, `BatchRunnerStatus`, `BatchItemStatus`, `BatchPacingSeconds`, `BatchQueueItem`, and `parseBatchJsonImport`) so existing callers and tests stay intact during incremental delivery.
- **Critical boot & middleware invariants (`src/chunk_me/main.py`):**
  - Preserve the lazy ASGI factory invariant (`"app" not in vars(chunk_me.main)`, asserted by `tests/unit/test_admin.py`).
  - Preserve exact Starlette middleware registration order in `create_app()`: `PostBodyLimitMiddleware` -> `CORSMiddleware` -> `GZipMiddleware` -> HTTP `request_context_and_security_headers` outermost.
- **Acyclic module graphs:** Pure helpers, prompts, SQL constants, and schemas sit at the leaves; orchestration services and React containers compose them without circular imports.
- **No behavior drift:** Keep `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, and `cd frontend && npm run build` green after every sub-phase.

---

### Target Inventory (>600 Lines) & Phased Decomposition Plan

| Phase | Target File | Current Lines | Split Target | Split ROI |
| :--- | :--- | ---: | :--- | :--- |
| **20A** | `frontend/src/components/results/ResultsCharts.tsx` | 1,045 | `components/results/charts/*` + barrel | High (Lowest risk) |
| **20A** | `frontend/src/components/results/parseResultsJson.ts` | 1,154 | `components/results/parser/*` + barrel | High |
| **20A** | `frontend/src/components/results/ResultsReportPage.tsx` | 961 | `useResultsReportLoader.ts`, `ReportHeaderActions.tsx`, `ReportKpiStrip.tsx` | Medium |
| **20B** | `src/chunk_me/services/arena.py` | 1,567 | `services/arena/` (`prompts.py`, `tracing.py`, `repository.py`, `service.py`) | High |
| **20B** | `src/chunk_me/services/retrieval.py` | 1,340 | `services/retrieval/` (`sql.py`, `hydration.py`, `rerank_stage.py`, `service.py`) | High |
| **20B** | `src/chunk_me/services/analyzer.py` | 990 | `services/analyzer/` (`code_detection.py`, `calibration.py`, `analyzer.py`) | Medium |
| **20B** | `src/chunk_me/services/evaluator.py` | 907 | `services/evaluator/` (`prompts.py`, `citations.py`, `evaluator.py`) + `core/sanitization.py` | Medium |
| **20B** | `src/chunk_me/services/results.py` | 851 | `services/results/` (`taxonomy.py`, `builder.py`, `repository.py`) | Medium |
| **20B** | `src/chunk_me/main.py` | 791 | `core/lifespan.py`, `core/middleware.py`, `core/spa.py` + thin `main.py` (~100L) | High |
| **20C** | `frontend/src/components/center-pane/CenterArenaPane.tsx` | 1,694 | `useSuggestedQuestions.ts`, `useBatchExecution.ts`, `SuggestedQuestionsBar.tsx`, `ArenaHistoryList.tsx` | High |
| **20C** | `frontend/src/components/center-pane/PipelineConfigDrawer.tsx` | 1,542 | `pipeline-config/` (`FormPrimitives.tsx`, `RetrievalSettingsSection.tsx`, `GenerationSettingsSection.tsx`, `PipelineSettingsPanel.tsx`) | High |
| **20C** | `frontend/src/components/left-pane/StrategyForm.tsx` | 1,026 | `strategy-form/` (`validation.ts`, `StrategySpecificFields.tsx`, `PreprocessingFields.tsx`) | Medium |
| **20C** | `frontend/src/components/center-pane/BatchRunnerPanel.tsx` | 667 | `batch-runner/` (`batchImport.ts`, `BatchQueueEditor.tsx`, `BatchExecutionProgress.tsx`) + thin shell/barrel (~190L) | Medium-High |
| **20C** | `frontend/src/components/left-pane/LeftPane.tsx` | 643 | `left-pane/` (`useLeftPaneDocuments.ts`, `HitlApprovalCard.tsx`) + layout container (~230L) | Medium |
| **20D** | `tests/unit/test_arena.py` | 3,139 | `arena_fixtures.py` + 5 domain-scoped test modules | High |
| **20D** | `tests/unit/test_evaluator.py` | 1,527 | `test_evaluator_citations.py`, `test_evaluator_judge.py`, `test_langfuse_observability.py` | Medium |
| **20D** | `tests/unit/test_bench_client.py` | 1,229 | Mirror `bench/`: `test_bench_estimator.py`, `test_bench_sse.py`, `test_bench_runner.py`, `test_bench_client.py` | Medium |
| **20D** | `tests/unit/test_llm_reranker.py` | 792 | `reranker_fixtures.py` + `test_llm_reranker.py` (~200L) + `test_retrieval_rerank_integration.py` (~460L) | Medium |

---

### Sub-Phase Breakdown

#### Phase 20A — Frontend Results Pure-Module Wins (Lowest Risk)
1. **`frontend/src/components/results/charts/`** (replacing monolithic `ResultsCharts.tsx`, 1,045L):
   - Extract independent SVG/HTML chart components into focused modules (`SuiteQualityChart.tsx`, `SuiteVerdictChart.tsx`, `SuiteLatencyChart.tsx`, `QuerySuiteHeatmap.tsx`, `StageLatencyChart.tsx`, `QualityCostParetoChart.tsx`, `FailureTaxonomyChart.tsx`, plus shared chart helpers).
   - Keep `ResultsCharts.tsx` as a thin barrel re-exporting all 7 chart components.
2. **`frontend/src/components/results/parser/`** (replacing monolithic `parseResultsJson.ts`, 1,154L):
   - `types.ts`: Exported TypeScript interfaces (`ParsedSideMetrics`, `ParsedSideEval`, `ParsedArenaResultRun`, `SuiteSummary`, `ParsedResultsDataset`).
   - `failureTaxonomy.ts`: Ground-truth matching, `classifySideFailureClient`, `computeFailureTaxonomyClient`.
   - `formatParsers.ts`: Primitive coercers plus `parseLangfuseRow`, `parseBatchScorecardPayload`, `parseNativeBenchmarkPayload`.
   - `aggregate.ts`: `runTotalCostUsd`, `compositeScore`, `summarizeRuns`, `finalizeDataset`, `parseResultsPayload`.
   - `csvExport.ts`: `csvEscape`, `buildCsvExport`.
   - Keep `parseResultsJson.ts` as a thin barrel re-exporting the public parser API.
3. **`frontend/src/components/results/ResultsReportPage.tsx`** (961L -> ~350L):
   - Extract `useResultsReportLoader.ts` (API/static/local-file report loading and slug routing), `ReportHeaderActions.tsx` (visibility badge, copy link, edit/delete/CSV controls), and `ReportKpiStrip.tsx` (headline KPI cards).

#### Phase 20B — Backend Core Services & App Boot (`services/` Packages & `core/` Split)
1. **`src/chunk_me/services/arena/`** (1,567L -> 4 modules + `__init__.py`):
   - `prompts.py` (~110L): System prompts, `order_chunks_for_context`, `build_grounded_rag_prompt`, `format_sse_event`.
   - `tracing.py` (~260L): Trace/span naming, index/config flattening, retrieval metadata & span builders.
   - `repository.py` (~170L): `ArenaRunNotFoundError`, `load_accessible_run`, `_load_trace_context`, `_persist_run`, `_update_run_side`, `_update_run_eval`.
   - `service.py` (~600L): `ArenaService` focusing strictly on SSE orchestration (`_stream_side`, `stream_run`, `stream_retry_side`, `_evaluate_and_score`).
2. **`src/chunk_me/services/retrieval/`** (1,340L -> 4 modules + `__init__.py`):
   - `sql.py` (~240L): `_DENSE_ONLY_SQL`, `_SPARSE_ONLY_SQL`, `_HYBRID_RRF_SQL`, `build_relaxed_or_query`.
   - `hydration.py` (~180L): `FusedCandidate`, `ParentChunkData`, `HydratedCandidate`, `_aggregate_parent_score`, `hydrate_parent_child_candidates`.
   - `rerank_stage.py` (~340L): `_RerankOutcome`, `_rrf_fallback`, `_invoke_reranker`, `_apply_child_rerank_then_hydrate`, `_apply_reranking`.
   - `service.py` (~380L): `IndexNotFoundError`, `IndexNotReadyError`, `HybridRetrievalService`.
3. **`src/chunk_me/services/analyzer/`** (990L -> 3 modules + `__init__.py`):
   - `code_detection.py` (~280L): Unfenced/line-numbered/BR-flattened code heuristics and regex constants.
   - `calibration.py` (~240L): `_apply_m14_calibration`, `calibrate_recommendation`.
   - `analyzer.py` (~420L): Format detection, stratified sampling, `DocumentStructureAnalyzer`.
4. **`src/chunk_me/services/evaluator/`** (907L -> 3 modules + `__init__.py`):
   - Move `sanitize_fallback_reason` into `src/chunk_me/core/sanitization.py` (re-exported from `evaluator` for backwards compatibility) to eliminate cross-service coupling from `documents.py`, `indexing.py`, and `arena.py`.
   - `prompts.py` (~180L): Judge prompt templates, `_SingleSideJudgeOutput`, passage formatting, prompt builders.
   - `citations.py` (~120L): `check_citations`, `_combine_fallback_reasons`, `_fallback_side_score`, `_composite_score`.
   - `evaluator.py` (~500L): `JudgeUsage`, `ArenaEvaluator`.
5. **`src/chunk_me/services/results/`** (851L -> 3 modules + `__init__.py`):
   - `taxonomy.py` (~220L): `is_abstention_entry`, `classify_side_failure`, `compute_failure_taxonomy`, `compute_report_total_cost`.
   - `builder.py` (~210L): `_load_session_arena_runs`, `_arena_run_to_entry`, `build_payload_from_arena_runs`, `_enrich_experiment_meta`.
   - `repository.py` (~350L): Domain exceptions, slug resolution, serialization, and CRUD (`list_reports`, `get_report_for_session`, `create_report`, `update_report`, `delete_report`).
6. **`src/chunk_me/main.py`** (791L -> ~100L composition root):
   - `src/chunk_me/core/lifespan.py` (~260L): `LazyCheckpointerInitializer`, `run_startup_task`, and `app_lifespan` (wiring DB, Redis, budget tracker, embedding/LLM providers, Langfuse observability, reranker registry, evaluator, indexing, retrieval, arena, LangGraph checkpointer, profiler agent, query generator, and cleanup worker).
   - `src/chunk_me/core/middleware.py` (~150L): `build_csp_header`, `apply_security_headers`, `resolve_request_id`, `PostBodyLimitMiddleware`, and the HTTP `request_context_and_security_headers` middleware registration helper.
   - `src/chunk_me/core/spa.py` (~250L): `ImmutableAssetsStaticFiles`, `resolve_public_origin`, `render_seo_meta_block`, `inject_route_seo`, and `mount_static_spa` (including `/robots.txt`, `/sitemap.xml`, and SPA fallback).
   - `src/chunk_me/main.py` (~100L): Thin composition root (`create_app`, `/livez`, lazy `__getattr__`, `run`) plus backward-compatible `_LazyCheckpointerInitializer` re-export.

#### Phase 20C — Frontend Workbench Panes
1. **`CenterArenaPane.tsx`** (1,694L -> ~450L container):
   - Extract `useSuggestedQuestions.ts` (question generation + category formatting helpers), `useBatchExecution.ts` (sequential batch runner state & cancellation), `SuggestedQuestionsBar.tsx`, and `ArenaHistoryList.tsx`.
2. **`PipelineConfigDrawer.tsx`** (1,542L -> `pipeline-config/` + ~350L drawer shell):
   - `FormPrimitives.tsx` (`StyledSelect`, `CheckboxRow`, `diffRingClass`, formatters), `RetrievalSettingsSection.tsx`, `GenerationSettingsSection.tsx`, and `PipelineSettingsPanel.tsx`.
3. **`StrategyForm.tsx`** (1,026L -> `strategy-form/` + ~250L shell):
   - `validation.ts` (`DEFAULT_CONFIGS`, `parseSeparatorsInput`, `validateConfig`), `StrategySpecificFields.tsx` (4 strategy fieldsets), and `PreprocessingFields.tsx` (spatial cleanup, dot-leaders, KV tables, contextual prefix, embedding provider).
4. **`BatchRunnerPanel.tsx`** (667L -> ~190L shell + barrel):
   - `batch-runner/batchImport.ts` (~160L): Exported batch types (`BatchRunnerStatus`, `BatchItemStatus`, `BatchPacingSeconds`, `BatchQueueItem`), `MAX_BATCH_QUERIES`, `makeBatchItem`, `parseBatchJsonImport`, and pure `parseBatchLines` helper (preserving `lastParsedKeyRef` draft-sync behavior).
   - `batch-runner/BatchQueueEditor.tsx` (~160L): Idle textarea editor, abstention tag toggle pills, pacing & AI Judge controls, and Save/Run actions.
   - `batch-runner/BatchExecutionProgress.tsx` (~150L): Active progress header, Pause/Resume/Skip/Stop controls, progress bar, auto-pause alert, and live queue status list.
5. **`LeftPane.tsx`** (643L -> ~230L layout container):
   - `left-pane/useLeftPaneDocuments.ts` (~250L): Document & model-catalog loading, file validation/upload, document/index CRUD & retry mutations, and profiler checkpoint hydration.
   - `left-pane/HitlApprovalCard.tsx` (~120L): `CLEAN_BASELINE_CHUNKING_CONFIG`, `formatStrategyLabel`, and HITL approval toggle + `StrategyForm` wrapper.

#### Phase 20D — Oversized Unit Test Suites
1. **`tests/unit/test_arena.py`** (3,139L): Split into `arena_fixtures.py`, `test_arena_schemas.py`, `test_arena_streaming.py`, `test_arena_retry_side.py`, `test_arena_api.py`, and `test_openrouter_provider.py`.
2. **`tests/unit/test_evaluator.py`** (1,527L): Split into `test_evaluator_citations.py`, `test_evaluator_judge.py`, and `test_langfuse_observability.py`.
3. **`tests/unit/test_bench_client.py`** (1,229L): Mirror `src/chunk_me/bench/` with `test_bench_estimator.py`, `test_bench_sse.py`, `test_bench_runner.py`, and `test_bench_client.py`.
4. **`tests/unit/test_llm_reranker.py`** (792L): Extract shared fakes/spies (`FakeLLMProvider`, `RecordingSpan`, `RecordingTrace`, `SpyObservability`, `DummyEmbeddingProvider`) into `tests/unit/reranker_fixtures.py`, keep direct `LLMListwiseReranker` unit tests in `test_llm_reranker.py` (~200L), and move `StubRetrievalService` + `HybridRetrievalService` fallback/telemetry integration tests to `tests/unit/test_retrieval_rerank_integration.py` (~460L).

---

### Explicitly Kept As-Is / Deferred (>600L)

The following files exceed 600 lines but are intentionally kept intact (alongside the 3 non-code exclusions: `uv.lock`, `frontend/package-lock.json`, `docs/DEV_LOG.md`):
- **`src/chunk_me/bench/schemas.py` (843L):** Cohesive Pydantic schema catalog; defer splitting (`config_schemas.py`, `result_schemas.py`, `io.py`) unless it exceeds ~1,000L.
- **`tests/unit/test_results_api.py` (865L):** Cohesive HTTP/service test suite; defer splitting taxonomy/builder vs HTTP CRUD tests unless `services/results/` expands significantly.
- **`tests/unit/test_documents_api.py` (734L):** 7 cohesive route tests sharing 3 tightly coupled fakes (`_FakeAsyncSession`, `_StubProfilerAgent`, `_StubIndexingService`); defer unless >900L.
- **`tests/unit/test_hydration.py` (652L):** 6 cohesive tests covering parent-child hydration and child-rerank aggregation; defer unless >900L.
- **`.agents/skills/env-status/scripts/env_status.py` (648L):** Standalone stdlib-only CLI skill script invoked directly without package install; splitting would introduce `sys.path` boilerplate.
- **`src/chunk_me/bench/client.py` (616L):** Already decomposed in Milestone 19 (`1,075L -> 5 modules`); remaining code is a single cohesive HTTP/SSE transport client.

---

### Verification Steps & Definition of Done
1. Zero files in `src/chunk_me/` or `frontend/src/` exceed ~600 lines (except the explicitly documented Keep As-Is / deferred cohesive files listed above).
2. All quality gates pass after the final sub-phase:
   - `uv run ruff check .`
   - `uv run ruff format --check .`
   - `uv run mypy .`
   - `uv run pytest`
   - `cd frontend && npm run build`
3. Append Milestone 20 entry to `docs/DEV_LOG.md` and mark Milestone 20 `Done` in `docs/PLAN.md`.

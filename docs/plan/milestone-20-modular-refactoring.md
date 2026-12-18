← [Master Plan](../PLAN.md) · [Prev: M19](milestone-19-cli-rag-bench.md)

# Milestone 20: Codebase Modular Refactoring — Decompose Oversized (>800L) Modules

### Goal & Scope
Decompose all monolithic backend services, frontend components/utilities, and oversized unit test suites (>800 lines) into focused, acyclic, single-responsibility modules without changing runtime behavior, HTTP/SSE contracts, PostgreSQL schemas, or Baseline-First RAG invariants.

The Milestone 19 decomposition of `src/chunk_me/bench/client.py` (1,075 lines -> `errors.py`, `estimator.py`, `sse.py`, `runner.py`, and `client.py`) serves as the reference pattern for preserving backward-compatible re-exports while isolating pure offline logic, protocol parsing, persistence, and transport orchestration.

### Dependencies & Guardrails
- **Zero new dependencies & zero schema changes:** No additions to `pyproject.toml` or `frontend/package.json`, and no Alembic migrations.
- **Backward-compatible re-exports:** Convert monolithic Python modules (`services/<name>.py`) into packages (`services/<name>/__init__.py`) and preserve barrel exports on frontend split targets (`parseResultsJson.ts`, `ResultsCharts.tsx`) so existing callers and tests stay intact during incremental delivery.
- **Acyclic module graphs:** Pure helpers, prompts, SQL constants, and schemas sit at the leaves; orchestration services and React containers compose them without circular imports.
- **No behavior drift:** Keep `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, and `cd frontend && npm run build` green after every sub-phase.

---

### Target Inventory (>800 Lines) & Phased Decomposition Plan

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
| **20B** | `src/chunk_me/bench/schemas.py` *(optional)* | 843 | Keep cohesive unless >1,000L (`config_schemas.py`, `result_schemas.py`, `io.py`) | Low |
| **20C** | `frontend/src/components/center-pane/CenterArenaPane.tsx` | 1,694 | `useSuggestedQuestions.ts`, `useBatchExecution.ts`, `SuggestedQuestionsBar.tsx`, `ArenaHistoryList.tsx` | High |
| **20C** | `frontend/src/components/center-pane/PipelineConfigDrawer.tsx` | 1,542 | `pipeline-config/` (`FormPrimitives.tsx`, `RetrievalSettingsSection.tsx`, `GenerationSettingsSection.tsx`, `PipelineSettingsPanel.tsx`) | High |
| **20C** | `frontend/src/components/left-pane/StrategyForm.tsx` | 1,026 | `strategy-form/` (`validation.ts`, `StrategySpecificFields.tsx`, `PreprocessingFields.tsx`) | Medium |
| **20D** | `tests/unit/test_arena.py` | 3,139 | `arena_fixtures.py` + 5 domain-scoped test modules | High |
| **20D** | `tests/unit/test_evaluator.py` | 1,527 | `test_evaluator_citations.py`, `test_evaluator_judge.py`, `test_langfuse_observability.py` | Medium |
| **20D** | `tests/unit/test_bench_client.py` | 1,229 | Mirror `bench/`: `test_bench_estimator.py`, `test_bench_sse.py`, `test_bench_runner.py`, `test_bench_client.py` | Medium |
| **20D** | `tests/unit/test_results_api.py` *(optional)* | 865 | Split alongside `services/results/` if needed | Low |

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

#### Phase 20B — Backend Core Services (`services/` Package Splits)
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
6. **`src/chunk_me/bench/schemas.py`** (843L — Optional / Low ROI):
   - Keep cohesive unless it exceeds ~1,000 lines; if split later, separate into `config_schemas.py`, `result_schemas.py`, and `io.py` with re-exports in `bench/schemas.py`.

#### Phase 20C — Frontend Workbench Complex Panes
1. **`CenterArenaPane.tsx`** (1,694L -> ~450L container):
   - Extract `useSuggestedQuestions.ts` (question generation + category formatting helpers), `useBatchExecution.ts` (sequential batch runner state & cancellation), `SuggestedQuestionsBar.tsx`, and `ArenaHistoryList.tsx`.
2. **`PipelineConfigDrawer.tsx`** (1,542L -> `pipeline-config/` + ~350L drawer shell):
   - `FormPrimitives.tsx` (`StyledSelect`, `CheckboxRow`, `diffRingClass`, formatters), `RetrievalSettingsSection.tsx`, `GenerationSettingsSection.tsx`, and `PipelineSettingsPanel.tsx`.
3. **`StrategyForm.tsx`** (1,026L -> `strategy-form/` + ~250L shell):
   - `validation.ts` (`DEFAULT_CONFIGS`, `parseSeparatorsInput`, `validateConfig`), `StrategySpecificFields.tsx` (4 strategy fieldsets), and `PreprocessingFields.tsx` (spatial cleanup, dot-leaders, KV tables, contextual prefix, embedding provider).

#### Phase 20D — Oversized Unit Test Suites
1. **`tests/unit/test_arena.py`** (3,139L): Split into `arena_fixtures.py`, `test_arena_schemas.py`, `test_arena_streaming.py`, `test_arena_retry_side.py`, `test_arena_api.py`, and `test_openrouter_provider.py`.
2. **`tests/unit/test_evaluator.py`** (1,527L): Split into `test_evaluator_citations.py`, `test_evaluator_judge.py`, and `test_langfuse_observability.py`.
3. **`tests/unit/test_bench_client.py`** (1,229L): Mirror `src/chunk_me/bench/` with `test_bench_estimator.py`, `test_bench_sse.py`, `test_bench_runner.py`, and `test_bench_client.py`.
4. **`tests/unit/test_results_api.py`** (865L — Optional): Split taxonomy/builder vs HTTP CRUD tests if `services/results/` is modified heavily.

---

### Verification Steps & Definition of Done
1. Zero files in `src/chunk_me/` or `frontend/src/` exceed ~800 lines (except explicitly deferred low-ROI schema files documented above).
2. All quality gates pass after the final sub-phase:
   - `uv run ruff check .`
   - `uv run ruff format --check .`
   - `uv run mypy .`
   - `uv run pytest`
   - `cd frontend && npm run build`
3. Append Milestone 20 entry to `docs/DEV_LOG.md` and mark Milestone 20 `Done` in `docs/PLAN.md`.

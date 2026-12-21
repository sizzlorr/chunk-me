# Implementation Plan: Codebase Modular Refactoring

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m20-modular-refactoring`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| Frontend Results (20A) | `frontend/src/components/results/{parseResultsJson.ts,ResultsCharts.tsx,ResultsReportPage.tsx}` + `parser/`, `charts/`, hooks & cards | Pure JSON parsers, failure taxonomy, CSV/report export, SVG chart components, report loader/header/KPI cards |
| Backend Core & Services (20B) | `src/chunk_me/core/sanitization.py`, `src/chunk_me/{lifespan,middleware,spa,main}.py`, `src/chunk_me/services/{evaluator,arena,retrieval,analyzer,results}/` | Acyclic leaf helpers, prompts, SQL, hydration, rerank stage, line scanner, calibration, taxonomy, repositories, thin composition root |
| Frontend Workbench (20C) | `frontend/src/components/center-pane/{CenterArenaPane,PipelineConfigDrawer,BatchRunnerPanel}.tsx`, `frontend/src/components/left-pane/{StrategyForm,LeftPane}.tsx` | Cohesive hooks, config sections, form validation & fieldsets, batch import/editor/progress, HITL card |
| Unit Tests (20D) | `tests/unit/{test_arena,test_evaluator,test_bench_client,test_llm_reranker}.py` -> fixtures + domain-scoped test files | Strictly typed shared fixtures and focused domain test modules mirroring production structure |

## 2. Ordered Implementation Checklist
### Phase 20A — Frontend Results Pure-Module Wins
- [x] **20A.1** Split `parseResultsJson.ts` into `parser/{types,failureTaxonomy,formatParsers,aggregate,csvExport}.ts` + thin barrel (`frontend/src/components/results/parseResultsJson.ts`)
- [x] **20A.2** Split `ResultsCharts.tsx` into `charts/{chartHelpers.ts,SuiteQualityChart.tsx,SuiteVerdictChart.tsx,SuiteLatencyChart.tsx,QuerySuiteHeatmap.tsx,StageLatencyChart.tsx,QualityCostParetoChart.tsx,FailureTaxonomyChart.tsx}` + thin barrel (`frontend/src/components/results/ResultsCharts.tsx`)
- [x] **20A.3** Split `ResultsReportPage.tsx` into `useResultsReportLoader.ts`, `ReportHeaderActions.tsx`, `ReportKpiStrip.tsx` + thin container (`frontend/src/components/results/ResultsReportPage.tsx`)
- [x] **20A.4** Verify `cd frontend && npm run build`

### Phase 20B — Backend Services Packages & `main.py`
- [x] **20B.1** Extract `src/chunk_me/core/sanitization.py`, update callers (`api/v1/documents.py`, `services/indexing.py`), and split `services/evaluator.py` into `services/evaluator/{prompts,citations,evaluator,__init__}.py`
- [x] **20B.2** Split `services/arena.py` into `services/arena/{prompts,tracing,repository,streaming,service,__init__}.py`
- [x] **20B.3** Split `services/retrieval.py` into `services/retrieval/{sql,hydration,rerank_stage,service,__init__}.py`
- [x] **20B.4** Split `services/analyzer.py` into `services/analyzer/{code_detection,scanner,calibration,analyzer,__init__}.py`
- [x] **20B.5** Split `services/results.py` into `services/results/{errors,taxonomy,builder,repository,__init__}.py`
- [x] **20B.6** Split `src/chunk_me/main.py` into `src/chunk_me/{lifespan,middleware,spa}.py` + thin `src/chunk_me/main.py`
- [x] **20B.7** Verify `uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest`

### Phase 20C — Frontend Workbench Panes
- [x] **20C.1** Split `CenterArenaPane.tsx` into `useSuggestedQuestions.ts`, `useBatchExecution.ts`, `useArenaConfig.ts`, `useArenaHistory.ts`, `SuggestedQuestionsBar.tsx`, `ArenaHistoryList.tsx` + thin container (`frontend/src/components/center-pane/CenterArenaPane.tsx`)
- [x] **20C.2** Split `PipelineConfigDrawer.tsx` into `pipeline-config/{FormPrimitives,RetrievalSettingsSection,GenerationSettingsSection,PipelineSettingsPanel,ModeSetupSection}.tsx` + thin drawer shell (`frontend/src/components/center-pane/PipelineConfigDrawer.tsx`)
- [x] **20C.3** Split `StrategyForm.tsx` into `strategy-form/{validation.ts,StrategySpecificFields.tsx,PreprocessingFields.tsx}` + thin shell (`frontend/src/components/left-pane/StrategyForm.tsx`)
- [x] **20C.4** Split `BatchRunnerPanel.tsx` into `batch-runner/{batchImport.ts,BatchQueueEditor.tsx,BatchExecutionProgress.tsx}` + thin shell/barrel (`frontend/src/components/center-pane/BatchRunnerPanel.tsx`)
- [x] **20C.5** Split `LeftPane.tsx` into `useLeftPaneDocuments.ts`, `HitlApprovalCard.tsx` + thin container (`frontend/src/components/left-pane/LeftPane.tsx`)
- [x] **20C.6** Verify `cd frontend && npm run build`

### Phase 20D — Oversized Unit Test Suites
- [x] **20D.1** Split `tests/unit/test_arena.py` (+ OpenRouter tests from `test_evaluator.py`) into `arena_fixtures.py`, `test_arena_schemas.py`, `test_arena_api.py`, `test_arena_retry_side.py`, `test_arena_streaming.py`, `test_arena_eval_streaming.py`, `test_arena_tracing_spans.py`, `test_arena_tracing_config.py`, `test_openrouter_provider.py`
- [x] **20D.2** Split `tests/unit/test_evaluator.py` into `evaluator_fixtures.py`, `test_evaluator_citations.py`, `test_evaluator_judge.py`, `test_langfuse_observability.py`
- [x] **20D.3** Split `tests/unit/test_bench_client.py` into `bench_fixtures.py`, `test_bench_estimator.py`, `test_bench_sse.py`, `test_bench_runner.py`, `test_bench_client.py`
- [x] **20D.4** Split `tests/unit/test_llm_reranker.py` into `reranker_fixtures.py`, `test_llm_reranker.py`, `test_retrieval_rerank_integration.py`

### Final Gates & Commit
- [x] **F.1** Run line-count audit across `src/`, `frontend/src/`, and `tests/` (all refactored & new files `<= 600L`)
- [x] **F.2** Run all `AGENTS.md` quality gates (`ruff check`, `ruff format --check`, `mypy`, `pytest`, `frontend npm run build`) and confirm baseline test count parity
- [x] **F.3** Commit changes on `feat/m20-modular-refactoring`

## 3. Verification Commands
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- `parseResultsJson.ts`: break `formatParsers` <-> `aggregate` cycle by returning intermediate `{ runs, explicitSideA, explicitSideB }` from format parsers and calling `finalizeDataset` in `aggregate.ts`.
- `services/*/__init__.py`: include all re-exported symbols (including test-imported private symbols) in `__all__` for `mypy --strict`.
- `services/retrieval/service.py`: keep `_load_authorized_index`, `_execute_retrieval_query`, and `_fetch_parents` on `HybridRetrievalService` (6 test subclasses override them).
- `main.py`: keep lazy `__getattr__("app")` and exact Starlette LIFO middleware order (`PostBodyLimitMiddleware` -> `CORSMiddleware` -> `GZipMiddleware` -> HTTP `request_context_and_security_headers`).
- `BatchRunnerPanel.tsx`: keep `draftText`, `lastParsedKeyRef`, and the sync `useEffect` in the shell.
- `PipelineConfigDrawer.tsx`: keep `drawerRef` on the outer `<div>` for capture-phase `Escape` detection.
- Do not edit `docs/DEV_LOG.md` or `docs/PLAN.md` during `start-issue`.

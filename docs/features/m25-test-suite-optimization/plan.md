# Implementation Plan: Test Suite Optimization & Dead `sse_demo` Removal

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m25-test-suite-optimization`
- **Issue:** [#16](https://github.com/sizzlorr/chunk-me/issues/16)

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `api/v1/` & `main.py` | `src/chunk_me/api/v1/sse_demo.py` (delete), `router.py`, `main.py` | Remove dead Milestone 1 SSE demo route & `include_demo_routes` param |
| `tests/conftest.py` | `tests/conftest.py` | Add shared `auth_headers`, `make_client`, `FakeScalarResult`, `FakeAsyncSession`, `make_document`, `make_index`, `make_document_features`, `StubProfilerAgent` |
| `tests/integration/` | `tests/integration/conftest.py` (new), all 8 `test_*.py` | Session-scoped PG/Redis engine & loop, prod guard, checkpoint setup, cleanup & shared helpers |
| `tests/evals/` | `tests/evals/test_rag_golden.py` | Lazy-import `deepeval` outside collection path |
| `tests/unit/*_fixtures.py` | `arena_fixtures.py`, `evaluator_fixtures.py`, `reranker_fixtures.py` | Unified spies, stubs, payload/run/candidate builders |
| `tests/unit/test_*.py` | Unit test files across bench, arena, eval, retrieval, DB, core API, ingestion, hooks | Phases 1–3 speedups, bug fixes, deletes, merges, parametrization & real `results` repository coverage |

## 2. Ordered Implementation Checklist
- [x] **1.** Create `docs/plan/milestone-25-test-suite-optimization.md`, update `docs/PLAN.md`, and draft `spec.md` / `plan.md`
- [x] **2.** Remove `src/chunk_me/api/v1/sse_demo.py`, `tests/unit/test_sse_demo.py`, `include_demo_routes` in `router.py` / `main.py`, and update `test_rate_limit.py`, `test_static_serving.py`, `test_health.py`
- [x] **3.** Create `tests/integration/conftest.py` and refactor all 8 integration test files (`loop_scope="session"`, shared engine/Redis/cleanup/stubs, checkpoint setup, halve Redis expiry, stub FlashRank in `test_hybrid_retrieval.py`, merge zero-runs test into `test_arena_benchmarks_db.py`)
- [x] **4.** Convert `tests/unit/test_agent_hooks.py` to in-process calls, trim duplicate regex cases, add CLI smoke test, and delete fragile `AGENTS.md` byte-size test
- [x] **5.** Lazy-import `deepeval` in `tests/evals/test_rag_golden.py`
- [x] **6.** Eliminate real sleeps & shrink oversized unit inputs (`test_embeddings.py`, `test_llm_reranker.py`, `test_cleanup.py`, `test_profiler_agent.py`, `test_parser.py`, `arena_fixtures.py`, `test_arena_streaming.py`, `test_figure_extractor.py`, `test_pdf_spatial.py`, `test_projection.py`, `test_table_compressor.py`, `test_chunkers.py`, `test_results_api.py`)
- [x] **7.** Fix tautological hash tests and clean up `tests/unit/test_chunking_schemas.py`
- [x] **8.** Optimize `test_bench_analysis.py`, `test_bench_schemas.py`, `test_agent_metrics.py` (delete duplicate 5-bucket test, parametrize invariants, cache module load & merge tiny tests)
- [x] **9.** Consolidate `tests/unit/arena_fixtures.py` & `evaluator_fixtures.py` and optimize `test_arena_*.py`, `test_evaluator_*.py`, `test_prompt_safety.py`, `test_langfuse_observability.py`, `test_openrouter_provider.py`
- [x] **10.** Consolidate `tests/unit/reranker_fixtures.py` and optimize `test_reranker.py`, `test_reranker_registry.py`, `test_retrieval_api.py`, `test_retrieval_rerank_integration.py`, `test_db_optimization.py`
- [x] **11.** Consolidate `tests/conftest.py` and optimize `test_config.py`, `test_health.py`, `test_cleanup.py`, `test_rate_limit.py`, `test_budget.py`, `test_documents_api.py` (merging `test_document_instructions.py` & projection invalidation), `test_results_api.py` (real `results/repository.py` coverage), `test_static_serving.py`
- [x] **12.** Optimize `test_profiler_agent.py`, `test_projection.py`, `test_table_compressor.py`, `test_vision_captioner.py`, `test_figure_api.py`, `test_figure_extractor.py`, `test_parser.py`
- [x] **13.** Run all quality gates (`ruff check`, `ruff format --check`, `mypy`, `pytest tests/unit`, `pytest`, `npm run build`), mark M25 `Done` in `docs/PLAN.md`, check off `plan.md`, and commit on `feat/m25-test-suite-optimization`

## 3. Verification Commands
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest tests/unit --durations=15 -q`
- `uv run pytest --durations=20 -q`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- `pytest-asyncio` `loop_scope="session"` must match between fixtures and all 8 integration test files.
- Never introduce `# noqa`, `@pytest.mark.skip`, `@pytest.mark.skipif`, or bare `except: pass`.
- Remember `mypy --strict` checks `tests/` as well as `src/`.
- Do not modify `docs/DEV_LOG.md` during `start-issue` (happens in `ship`).

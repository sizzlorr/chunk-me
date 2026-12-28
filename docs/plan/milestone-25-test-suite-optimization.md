← [Master Plan](../PLAN.md) · [Prev: M24](milestone-24-db-performance-optimization.md)

# Milestone 25: Test Suite Optimization & Dead SSE Demo Removal

- **GitHub Issue:** [#16](https://github.com/sizzlorr/chunk-me/issues/16)

### Goal & Scope
Optimize the ChunkMe test suite across unit, integration, and eval layers (~20% LOC reduction, ~50% faster full runtime) while fixing real test hazards/blind spots and removing leftover Milestone 1 `sse_demo` scaffolding:

1. **Dead Route Removal:** Delete `src/chunk_me/api/v1/sse_demo.py` and `tests/unit/test_sse_demo.py`; simplify `build_api_v1_router()` in `src/chunk_me/api/v1/router.py` and `src/chunk_me/main.py`; replace `/api/v1/sse/demo` usages in `test_rate_limit.py`, `test_static_serving.py`, and `test_health.py`.
2. **Phase 1 — High-ROI Speedups & Bug Fixes:**
   - Add `tests/integration/conftest.py` with session-scoped Postgres/Redis engine & loop (`loop_scope="session"`), `APP_ENV=production` safety guard, idempotent LangGraph checkpoint table setup, shared document cleanup, and reusable embedder/vision/payload helpers.
   - Run `tests/unit/test_agent_hooks.py` in-process instead of spawning ~124 Python subprocesses (keeping a small CLI smoke test).
   - Lazy-import `deepeval` in `tests/evals/test_rag_golden.py` so collection never pays `deepeval` import time.
   - Eliminate real `asyncio.sleep` calls (`test_embeddings.py`, `test_llm_reranker.py`, `test_cleanup.py`, `test_profiler_agent.py`, `test_parser.py`, `arena_fixtures.py`, `test_arena_streaming.py`, and halve the Redis expiry window).
   - Shrink oversized synthetic PDFs, PCA matrices, semantic chunker fixture, duplicate ONNX load in `test_hybrid_retrieval.py`, and 10 MiB payload allocation in `test_results_api.py`.
   - Fix tautological M14/M15 hash compatibility tests in `tests/unit/test_chunking_schemas.py` by asserting hardcoded pre-M14 canonical JSON SHA-256 digests.
3. **Phase 2 — High-Confidence Deletes & Merges/Parametrization:**
   - Delete duplicate/brittle tests (duplicate 5-bucket test in `test_bench_analysis.py`, SQL string-grep tests, constant mirrors, dead lines, doc byte-size meta-test, duplicate projection cache eviction test, `test_document_instructions.py` merged into `test_documents_api.py`, `test_query_arena_benchmarks_handles_zero_matching_runs` merged into `test_arena_benchmarks_db.py`).
   - Merge/parametrize near-identical test blocks across bench, arena, evaluator, retrieval, DB optimization, config, health, cleanup, rate limit, budget, documents, results, static serving, profiler, analyzer, table compressor, vision captioner, figures, and query generator.
4. **Phase 3 — Fixture & Boilerplate Deduplication + Real Repository Coverage:**
   - Consolidate shared helpers in `tests/conftest.py`, `tests/unit/arena_fixtures.py`, `tests/unit/evaluator_fixtures.py`, `tests/unit/reranker_fixtures.py`, and `tests/unit/bench_fixtures.py`.
   - Replace `_InMemoryReportStore` in `tests/unit/test_results_api.py` with `FakeAsyncSession`-backed tests exercising the real `src/chunk_me/services/results/repository.py`.

### Guardrails
- Zero loss of behavioral, security, auth, isolation, or contract coverage.
- Zero changes to production pipeline defaults, `config_hash` semantics, API response contracts, or DB schema (zero new migrations).
- Strictly follow `mypy --strict`, `ruff`, and hook guardrails (no `# noqa`, `@pytest.mark.skip`, `@pytest.mark.skipif`, or bare `except: pass`).

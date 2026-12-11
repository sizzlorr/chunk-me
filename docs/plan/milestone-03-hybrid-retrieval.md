← [Master Plan](../PLAN.md) · [Prev: M2](milestone-02-chunking-ingestion.md) · [Next: M4](milestone-04-profiler-frontend-shell.md)

# Milestone 3: Hybrid Search (RRF), Parent-Child Hydration & FlashRank Reranking (Backend Only)

### Goal & Scope
Implement the two-stage retrieval engine combining dense `pgvector` similarity and sparse PostgreSQL Full-Text Search via Reciprocal Rank Fusion (RRF), parent-child context hydration, local ONNX Cross-Encoder reranking via `FlashRank`, and structured Retrieval Telemetry.

### Dependencies (`uv add`)
- `flashrank>=0.2.10` (ONNX Runtime CPU Cross-Encoder using `ms-marco-MiniLM-L-12-v2`, ~100MB, zero PyTorch)

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── schemas/
│   │   └── retrieval.py             # RetrieveRequest, RetrievedChunk, RetrievalTelemetry, RetrieveResponse
│   ├── services/
│   │   ├── reranker.py              # Reranker Protocol + FlashRankReranker (asyncio.to_thread)
│   │   └── retrieval.py             # HybridRetrievalService (embed -> RRF SQL -> hydrate -> rerank)
│   └── api/v1/
│       └── retrieval.py             # POST /api/v1/documents/{document_id}/retrieve (debug/test endpoint)
└── tests/
    ├── unit/
    │   ├── test_reranker.py         # FlashRank wrapper, score mapping, empty input, thread offload
    │   └── test_hydration.py        # Parent deduplication & best-child score retention
    └── integration/
        └── test_hybrid_retrieval.py # End-to-end RRF SQL + parent-child hydration + rerank on Postgres
```

### Core Components & Contracts
1. **RRF Hybrid SQL Query (`services/retrieval.py`)**:
   - Scoped strictly to `index_id` (single document + single strategy) and `embedding IS NOT NULL` (automatically targeting standard chunks or child chunks).
   - **Vector CTE**: top `candidate_k` (e.g., `max(top_k * 4, 30)`) ordered by `embedding <=> :query_vec` (`dense_rank`, `dense_score = 1 - distance`).
   - **Lexical CTE**: top `candidate_k` matching `tsv @@ websearch_to_tsquery('english', :query)` ordered by `ts_rank_cd(tsv, ...)` (`sparse_rank`, `sparse_score`).
   - **RRF Fusion CTE**: `FULL OUTER JOIN` on `chunk_id`, computing `rrf_score = COALESCE(1.0 / (:rrf_k + dense_rank), 0) + COALESCE(1.0 / (:rrf_k + sparse_rank), 0)` (default `rrf_k = 60`).
2. **Parent-Child Hydration**:
   - If matched chunks have `parent_chunk_id IS NOT NULL`, bulk-fetch parent chunks in one `SELECT ... WHERE id IN (...)` query.
   - Deduplicate by `parent_chunk_id` (keeping the highest-scoring matched child snippet as `matched_excerpt`, while substituting `content = parent.content` so both FlashRank and the LLM evaluate the full parent context).
3. **`FlashRankReranker` (`services/reranker.py`)**:
   - Lazily initialized singleton stored on `app.state` (using `settings.flashrank_cache_dir`, model `ms-marco-MiniLM-L-12-v2`), wrapped in `await asyncio.to_thread(self._rerank_sync, query, passages)`.
   - Preserves `dense_score`, `sparse_score`, `rrf_score`, and attaches `rerank_score` so the Telemetry UI (Milestone 6) can visualize rank shifts (`raw_rank` vs `final_rank`).
4. **`RetrievalTelemetry`**:
   - Captures `embed_ms`, `db_search_ms`, `rerank_ms`, `total_ms`, `dense_candidates`, `sparse_candidates`, `fused_candidates`, `reranker_enabled`, and `strategy`.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
2. `uv run pytest` -> unit & Postgres integration tests verify dense-only match, exact-keyword FTS match, RRF boost when both match, parent-child deduplicated hydration, and rerank score ordering.
3. Append Milestone 3 entry to `DEV_LOG.md`.

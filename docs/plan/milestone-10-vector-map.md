← [Master Plan](../PLAN.md) · [Prev: M9](milestone-09-document-instructions.md) · [Next: M11](milestone-11-query-gen-batch-runner.md)

# Milestone 10: 2D Embedding Space Visualization (Chunk & Query Vector Map)

### Goal & Scope
Visualize the active index's 768-dimensional chunk embeddings alongside the user's query point in an interactive 2D scatter plot inside the Right Telemetry Pane using pure NumPy SVD PCA and cached embeddings.

### Dependencies
- Zero new backend or frontend dependencies (uses existing `numpy` + custom interactive SVG).

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── schemas/
│   │   └── projection.py                     # VectorProjectionPoint, VectorProjectionResponse
│   ├── services/
│   │   └── projection.py                     # NumPy SVD 2D PCA + Redis basis caching + query projection
│   └── api/v1/
│       └── indexes.py                        # GET /api/v1/documents/{document_id}/indexes/{index_id}/projection
├── frontend/src/
│   ├── api/
│   │   ├── types.ts                          # Mirror VectorProjectionPoint & VectorProjectionResponse
│   │   └── client.ts                         # getIndexProjection(documentId, indexId, query?)
│   └── components/right-pane/
│       ├── RightTelemetryPane.tsx            # Add 3rd tab: Run Inspector | Vector Map | Benchmarks
│       └── VectorMap.tsx                     # Interactive SVG 2D scatter plot (Query, Top-K, Near-Miss, Other)
└── tests/unit/
    └── test_projection.py                    # Deterministic PCA SVD math, <2 chunks edge case, Redis cache & query projection
```

### Core Components & Contracts
1. **Pure NumPy SVD 2D PCA (`services/projection.py`)**:
   - Loads embedded chunks (`embedding IS NOT NULL`) for `index_id` (session-isolated, safely capped at e.g. 1,000 chunks).
   - Offloads mean-centering + `numpy.linalg.svd(..., full_matrices=False)` via `await asyncio.to_thread(...)` to project 768-dim vectors into 2D (`pc1`, `pc2`), normalizing coordinates to `[-1, 1]` and recording explained variance ratios.
   - Caches the 2D chunk points and PCA projection basis (`mean`, `components_2`, `scale`) in Redis keyed by `proj:v1:{index_id}`.
   - When optional `query` is supplied, resolves `await embedding_provider.embed_query(query)` (hitting the 7-day Redis query-embedding cache with 0 Gemini API calls for any recent Arena run) and projects `(q - mean) @ components_2` into the identical normalized coordinate space.
2. **Interactive SVG Scatter Plot (`VectorMap.tsx`)**:
   - Added as a 3rd tab **`Vector Map`** in `RightTelemetryPane.tsx` (`Run Inspector` | `Vector Map` | `Benchmarks`).
   - Supports Strategy A / Strategy B switching when viewing a `strategy_comparison` run.
   - Color-codes markers using the active run's retrieval results:
     - **Query point** (diamond marker)
     - **Top-K retrieved chunks** (cyan circles with rank numbers `#1..#k`)
     - **Near-Miss cutoff chunks** (amber circles from Milestone 8)
     - **All other index chunks** (muted slate dots)
   - Hovering shows section/page/rank tooltip; clicking a point reveals its chunk snippet and scores cleanly below the plot.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest -v` -> all pass.
2. `cd frontend && npm run build` -> passes cleanly with 0 errors.
3. Append Milestone 10 entry to `docs/DEV_LOG.md`.

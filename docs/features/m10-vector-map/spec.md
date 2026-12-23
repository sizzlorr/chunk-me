# Feature Spec: 2D Embedding Space Visualization (Chunk & Query Vector Map)

- **ID:** `m10`
- **Source:** [docs/plan/milestone-10-vector-map.md](../../plan/milestone-10-vector-map.md)
- **Branch:** `feat/m10-vector-map`
- **Date:** 2026-12-23

## 1. Objective
Visualize the active index's 768-dimensional chunk embeddings alongside the user's query point in an interactive 2D scatter plot inside the Right Telemetry Pane using pure NumPy SVD PCA and Redis-cached projection bases. This lets engineers immediately inspect cluster geometry, verify why Top-K and Near-Miss chunks were selected, and compare retrieval strategies side by side.

## 2. Scope & Non-Goals
- **In Scope:**
  - Read-only 2D PCA projection endpoint `GET /api/v1/documents/{document_id}/indexes/{index_id}/projection` with optional `query` parameter.
  - Pure NumPy SVD 2D PCA offloaded via `asyncio.to_thread(...)`, with deterministic sign convention and `[-1, 1]` normalization.
  - Redis caching of projected points and PCA basis (`mean`, `components_2`, `scale`) under `proj:v1:{index_id}` plus best-effort invalidation on index deletion/retry.
  - Cached query embedding lookup using the index's configured `embedding_provider` (`gemini` or `openrouter`) and projection into the identical coordinate space.
  - Interactive SVG scatter plot (`VectorMap.tsx`) mounted as a 3rd tab (`Run Inspector` | `Vector Map` | `Benchmarks`) in `RightTelemetryPane.tsx`.
  - Side A / Side B switching for multi-retrieval runs (`strategy_comparison` and `ablation`) and ready-index selection when no Arena run is selected.
  - Unit and API tests covering SVD math, edge cases, Redis caching, query projection, graceful errors, and endpoint auth/status mapping.
- **Out of Scope / Non-Goals:**
  - New Python or frontend dependencies (no `scikit-learn`, `umap-learn`, `d3`, `recharts`, `plotly`).
  - Database schema changes or Alembic migrations (zero new tables/columns).
  - Non-linear dimensionality reduction (t-SNE/UMAP) or 3D projections.
  - Changes to ingestion, chunking, retrieval, or evaluation pipelines.

## 3. Functional Requirements
1. **FR-1 — Pure NumPy SVD 2D PCA:** Load embedded chunks (`embedding IS NOT NULL`) for an authorized `ready` index (capped at 1,000 chunks ordered by `chunk_index, id`), compute mean-centered `np.linalg.svd(..., full_matrices=False)` inside `asyncio.to_thread(...)`, apply deterministic largest-magnitude sign flipping, normalize chunk coordinates to `[-1, 1]`, and return `(pc1, pc2)` explained variance ratios.
2. **FR-2 — Redis Basis Caching & Invalidation:** Cache projected chunk points, counts, truncation flag, variance ratios, and PCA basis (`mean`, `components_2`, `scale`) under `proj:v1:{index_id}` (24h TTL). Fail open on Redis errors. Invalidate best-effort on `DELETE /api/v1/indexes/{index_id}` and `POST /api/v1/indexes/{index_id}/retry`.
3. **FR-3 — Optional Query Projection:** When `query` is provided (non-blank), resolve the index's configured `embedding_provider` (`gemini` or `openrouter`), call `embed_query(query)` (hitting the 7-day Redis query cache with 0 API calls for recent Arena runs), and project `(q - mean) @ components_2.T / scale` into the same coordinate space. On missing API key or provider error, return chunk points intact with `query_point=None` and a sanitized `query_warning`.
4. **FR-4 — Session-Isolated Endpoint:** Expose `GET /api/v1/documents/{document_id}/indexes/{index_id}/projection?query=...` protected by Bearer JWT auth, session + IP rate limits (`fail_closed=False` so Redis outages degrade to the bounded in-memory sliding-window limiter while `DailyBudgetTracker` still guards uncached query embeddings), and `is_demo=True OR session_id == current_session.session_id` access scoping. Map missing/inaccessible index to `404` and non-`ready` index to `409`.
5. **FR-5 — Interactive SVG Vector Map UI:** Add a **`Vector Map`** tab in `RightTelemetryPane.tsx` displaying an interactive SVG scatter plot color-coding:
   - **Query point** (rose diamond marker with subtle dashed links to Top-K markers)
   - **Top-K retrieved chunks** (cyan circles labeled with rank `#1..#k`)
   - **Near-Miss cutoff chunks** (amber circles)
   - **Other index chunks** (muted slate dots)
   Support hover tooltip inside the plot container, click/keyboard selection revealing a detail card below the plot, Side A / Side B switching on dual-retrieval runs, parent-child matching on both `source_chunk_id` and `chunk_id`, and a fullscreen map modal with zoom in (`+`), zoom out (`-`), default-size reset (`0`), cursor-anchored wheel zoom, and drag-to-pan navigation.

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Strictly read-only visualization; zero changes to default baseline ingestion, chunking, retrieval, reranking, or prompting behavior, and no `config_hash` impact.
- **Async / Concurrency:** NumPy SVD computation is offloaded via `asyncio.to_thread(...)` so the FastAPI event loop never blocks.
- **Auth & Isolation:** Signed Bearer JWT (`Authorization: Bearer <token>`) only; queries scoped to `is_demo=True OR session_id == current_session.session_id`.
- **Observability:** No extra LLM calls; uses existing `EmbeddingProvider` caching and structured warning logs on cache/query degradation.
- **Stack Guardrails:** Zero new dependencies; no `litellm`, `torch`, `sentence-transformers`, `EventSource`, cookie auth, or `os.environ`.

## 5. API, Schema & Database Contracts
- **Backend Schemas (`src/chunk_me/schemas/projection.py`):**
  - `VectorProjectionPoint`: `chunk_id`, `chunk_index`, `chunk_level`, `x`, `y`, `page_number`, `section_path`, `token_count`, `snippet`
  - `QueryProjectionPoint`: `query`, `x`, `y`
  - `VectorProjectionResponse`: `document_id`, `index_id`, `strategy`, `total_embedded_chunks`, `projected_chunks`, `truncated`, `explained_variance_ratio`, `points`, `query_point`, `query_warning`, `cached`
  - Re-exported in `src/chunk_me/schemas/__init__.py`.
- **API Endpoint (`src/chunk_me/api/v1/indexes.py` + `router.py`):**
  - `GET /api/v1/documents/{document_id}/indexes/{index_id}/projection?query=<optional, max 4000 chars>`
  - Registered via `indexes.documents_router` on `/api/v1`.
- **Database / Alembic:** None (reuses existing `documents`, `document_indexes`, and `chunks` tables).
- **Frontend Types & UI (`frontend/src/api/types.ts`, `client.ts`, `components/right-pane/VectorMap.tsx`, `RightTelemetryPane.tsx`, `WorkbenchShell.tsx`):**
  - Exact TypeScript parity for `VectorProjectionPoint`, `QueryProjectionPoint`, and `VectorProjectionResponse`.
  - `apiClient.getIndexProjection(documentId, indexId, query?, signal?)` using native `fetch()` + `AbortSignal`.
  - 3-tab bar in `RightTelemetryPane.tsx`: `Run Inspector` | `Vector Map` | `Benchmarks`.

## 6. Edge Cases & Failure Modes
- **0 or 1 embedded chunks:** Return empty or single `(0.0, 0.0)` point without SVD crash; if `query` is supplied, return `query_point=None` with an explanatory `query_warning`.
- **2 embedded chunks (rank-1 SVD):** Pad second component row with zeros so `components_2` always has shape `(2, D)` and `y` coordinates remain `0.0` (no `NaN`/index error).
- **Identical / zero-variance vectors:** Guard `scale = max_abs if max_abs > 1e-12 else 1.0` and `total_var > 1e-12` to avoid division by zero or `NaN`.
- **> 1,000 embedded chunks:** Cap projection sample at 1,000 ordered by `chunk_index, id`, report `total_embedded_chunks`, `projected_chunks`, and `truncated=True`, and display truncation note in UI footer.
- **Parent-child hydration IDs:** Only child chunks store embeddings; match retrieved/near-miss markers on both `source_chunk_id` and `chunk_id`.
- **Out-of-distribution query point outside `[-1, 1]`:** Expand SVG domain dynamically over `[-1, 1] ∪ all points ∪ query_point` with 12% margin so markers never clip.
- **Embedding API key missing / provider error during query projection:** Catch `MissingEmbeddingApiKeyError` and `EmbeddingServiceError`, log warning, return chunk points with `query_point=None` and sanitized `query_warning`.
- **Redis unavailable:** Fail open and compute projection directly from PostgreSQL.

## 7. Acceptance Criteria
- [x] `compute_pca_2d` produces deterministic, `[-1, 1]`-bounded coordinates and handles `0`, `1`, `2`, and identical-vector edge cases without `NaN` or exceptions.
- [x] `project_query_vector` maps a vector equal to an existing chunk to identical `(x, y)` coordinates (within `1e-5`).
- [x] Redis caches `proj:v1:{index_id}` (`cached=False` then `cached=True`), fails open when unavailable, and invalidates on index delete/retry.
- [x] `GET /api/v1/documents/{document_id}/indexes/{index_id}/projection` enforces JWT auth, session isolation, query length limit, and `404`/`409` error mapping.
- [x] `VectorMap.tsx` renders Query, Top-K, Near-Miss, and Other markers with hover tooltips, click detail card, Side A / Side B toggle, ready-index selector fallback, and parent-child `source_chunk_id` matching.
- [x] All quality gates pass: `ruff check`, `ruff format --check`, `mypy --strict`, `pytest`, and `cd frontend && npm run build`.

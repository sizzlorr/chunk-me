# Implementation Plan: 2D Embedding Space Visualization (Chunk & Query Vector Map)

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m10-vector-map`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `schemas/` | `src/chunk_me/schemas/projection.py`, `src/chunk_me/schemas/__init__.py` | Strict Pydantic v2 models (`VectorProjectionPoint`, `QueryProjectionPoint`, `VectorProjectionResponse`) and re-exports |
| `services/` | `src/chunk_me/services/projection.py` | Pure NumPy SVD 2D PCA, deterministic sign convention, Redis basis caching/invalidation, cached query projection, session-scoped DB reads |
| `lifespan` | `src/chunk_me/lifespan.py` | Construct `VectorProjectionService` singleton on `app.state.projection_service` |
| `api/v1/` | `src/chunk_me/api/v1/indexes.py`, `src/chunk_me/api/v1/router.py` | `GET /api/v1/documents/{document_id}/indexes/{index_id}/projection`, auth/rate-limit/error mapping, cache invalidation on delete/retry |
| `frontend/src/` | `frontend/src/api/types.ts`, `frontend/src/api/client.ts`, `frontend/src/components/right-pane/VectorMap.tsx`, `frontend/src/components/right-pane/RightTelemetryPane.tsx`, `frontend/src/components/WorkbenchShell.tsx` | TS schema parity, API client method, interactive SVG scatter plot, 3rd telemetry tab (`Vector Map`), pass ready `indexes` |
| `tests/` | `tests/conftest.py`, `tests/unit/test_projection.py` | `FakeRedis.set/delete`, unit tests for PCA SVD, caching, query projection, graceful errors, and endpoint contracts |

## 2. Ordered Implementation Checklist
- [x] **1.** Create `src/chunk_me/schemas/projection.py` and re-export models in `src/chunk_me/schemas/__init__.py`.
- [x] **2.** Implement `src/chunk_me/services/projection.py` (`compute_pca_2d`, `project_query_vector`, `build_projection_cache_key`, `invalidate_projection_cache`, `VectorProjectionService`).
- [x] **3.** Wire `VectorProjectionService` in `src/chunk_me/lifespan.py`.
- [x] **4.** Add `documents_router` and `GET /api/v1/documents/{document_id}/indexes/{index_id}/projection` plus cache invalidation in `src/chunk_me/api/v1/indexes.py`, and register `indexes.documents_router` in `src/chunk_me/api/v1/router.py`.
- [x] **5.** Add `VectorProjectionPoint`, `QueryProjectionPoint`, `VectorProjectionResponse` to `frontend/src/api/types.ts` and `getIndexProjection` to `frontend/src/api/client.ts`.
- [x] **6.** Create `frontend/src/components/right-pane/VectorMap.tsx`, add the `Vector Map` tab to `frontend/src/components/right-pane/RightTelemetryPane.tsx`, and pass `indexes` from `frontend/src/components/WorkbenchShell.tsx`.
- [x] **7.** Extend `FakeRedis` (`set`, `delete`) in `tests/conftest.py` and write `tests/unit/test_projection.py`.
- [x] **8.** Run all quality gates (`ruff check`, `ruff format --check`, `mypy`, `pytest`, `cd frontend && npm run build`) and fix any issues.

## 3. Verification Commands
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- **Parent-child hydration IDs:** Only child chunks carry embeddings; `VectorMap.tsx` must register both `source_chunk_id` and `chunk_id` when coloring retrieved/near-miss markers.
- **SVD sign ambiguity:** Flip singular vectors deterministically so the largest-magnitude element is positive.
- **Out-of-distribution query projection:** Expand SVG axes beyond `[-1, 1]` when `query_point` falls outside the chunk bounding box.
- **Zero-variance / tiny indexes:** Guard `N < 2`, rank-1 SVD, and `max_abs <= 1e-12` against division by zero and `NaN`.
- **Defer `docs/DEV_LOG.md` & `docs/PLAN.md`:** Handled later in `ship`, not during `start-issue`.

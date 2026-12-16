# Implementation Plan: Configurable Reranker Selection & Table-Aware Reranking

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m16-configurable-reranker`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `core/` & `llm/` | `src/chunk_me/core/config.py`, `src/chunk_me/services/llm/catalog.py`, `.env.example` | Settings for LRU cap and LLM reranker; `TYPE_CHECKING` circular-import guard in catalog |
| `schemas/` | `src/chunk_me/schemas/retrieval.py`, `src/chunk_me/schemas/arena.py` | `FlashRankModel`, `RerankerModel`, `RetrieveRequest.reranker_model`, `SidePipelineConfig.reranker_model` & `retrieval_key()` |
| `services/` | `src/chunk_me/services/reranker.py`, `src/chunk_me/services/retrieval.py`, `src/chunk_me/services/arena.py` | `RerankerRegistry`, `LLMListwiseReranker`, per-request/per-side resolution, timeout/error RRF fallback, Langfuse spans/metadata |
| `api/v1/` & `main.py` | `src/chunk_me/main.py`, `src/chunk_me/api/v1/retrieval.py` | App lifespan wiring (`reranker_registry`, default-only warmup) and retrieval route forwarding |
| `frontend/src/` | `frontend/src/api/types.ts`, `frontend/src/utils/pipelineConfig.ts`, `PipelineConfigDrawer.tsx`, `ArenaControls.tsx`, `CenterArenaPane.tsx`, `LatencyBreakdown.tsx` | TypeScript parity, Reranker Model `<select>`, diff pills, `MiniLM vs LLM Rerank` preset, active reranker telemetry badge |
| `docs/` & `tests/` | `docs/RAG_CONFIG_SPEC.md`, `tests/unit/test_reranker_registry.py`, `tests/unit/test_llm_reranker.py`, `tests/unit/test_arena_reranker_ablation.py` | Spec docs + unit coverage for registry, LLM reranker, and Arena ablation |

## 2. Ordered Implementation Checklist
- [x] **1.** Verify clean `main` branch, create `feat/m16-configurable-reranker`, and commit/write `spec.md` & `plan.md`. (`docs/features/m16-configurable-reranker/`)
- [x] **2.** Guard `Settings` import with `TYPE_CHECKING` in catalog, add Milestone 16 settings & validator, and document env vars. (`src/chunk_me/services/llm/catalog.py`, `src/chunk_me/core/config.py`, `.env.example`)
- [x] **3.** Add `FlashRankModel`, `RerankerModel`, `RetrieveRequest.reranker_model`, and `SidePipelineConfig.reranker_model` (including `retrieval_key()`). (`src/chunk_me/schemas/retrieval.py`, `src/chunk_me/schemas/arena.py`)
- [x] **4.** Implement `CURATED_FLASHRANK_MODELS`, `CURATED_RERANKER_MODELS`, thread-safe LRU `RerankerRegistry`, `ListwiseRerankResponse`, and `LLMListwiseReranker`. (`src/chunk_me/services/reranker.py`)
- [x] **5.** Update `HybridRetrievalService`, FastAPI lifespan, retrieval API route, and `ArenaService` for per-side reranker resolution, timeout/error fallback, and Langfuse instrumentation. (`src/chunk_me/services/retrieval.py`, `src/chunk_me/main.py`, `src/chunk_me/api/v1/retrieval.py`, `src/chunk_me/services/arena.py`)
- [x] **6.** Mirror `RerankerModel` / `RERANKER_MODELS` in TypeScript and wire UI controls, preset, diff pills, and telemetry badge. (`frontend/src/api/types.ts`, `frontend/src/utils/pipelineConfig.ts`, `frontend/src/components/center-pane/PipelineConfigDrawer.tsx`, `frontend/src/components/center-pane/ArenaControls.tsx`, `frontend/src/components/center-pane/CenterArenaPane.tsx`, `frontend/src/components/right-pane/LatencyBreakdown.tsx`)
- [x] **7.** Update `docs/RAG_CONFIG_SPEC.md` and write unit tests (`test_reranker_registry.py`, `test_llm_reranker.py`, `test_arena_reranker_ablation.py`). (`docs/RAG_CONFIG_SPEC.md`, `tests/unit/`)
- [x] **8.** Run all quality gates (`ruff`, `mypy`, `pytest`, `npm run build`), verify `git status`, and commit on `feat/m16-configurable-reranker`.

## 3. Verification Commands
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- Avoid circular import between `core/config.py` and `services/llm/catalog.py` by gating `Settings` behind `TYPE_CHECKING` in `catalog.py`.
- Keep `HybridRetrievalService` backwards-compatible when `reranker_registry` is `None` and when unit test stubs implement the plain `Reranker.rerank(query, candidates, *, top_k)` signature without `trace` / `span_name` kwargs.
- Keep `RetrievalTelemetry.reranker_model: str | None` backwards-compatible with existing persisted `arena_runs` JSONB rows.

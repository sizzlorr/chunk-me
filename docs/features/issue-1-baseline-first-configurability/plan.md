# Implementation Plan: Fix Hidden Pipeline Magic & Unconfigurable RAG Options

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/issue-1-baseline-first-configurability`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `core/` & `.env.example` | `src/chunk_me/core/config.py`, `src/chunk_me/main.py`, `.env.example` | Remove dead retrieval settings; add & wire rerank pool defaults |
| `schemas/` | `src/chunk_me/schemas/chunking.py`, `retrieval.py`, `arena.py` | Config fields, validation, backward-compatible `config_hash`, telemetry & request parity |
| `services/` | `src/chunk_me/services/chunkers/markdown.py`, `semantic.py`, `reranker.py`, `retrieval.py`, `arena.py` | Opt-in chunking behavior, `strict_only` SQL, rerank pool/telemetry, retry-side `run_eval` |
| `api/v1/` | `src/chunk_me/api/v1/retrieval.py` | Wire rerank pool settings and `rerank_pool_size` request parameter |
| `frontend/src/` | `api/types.ts`, `utils/pipelineConfig.ts`, `left-pane/*`, `center-pane/*`, `right-pane/LatencyBreakdown.tsx` | Schema parity, Advanced UI options, Clean Baseline controls, pills, retry parity, telemetry UI |
| `tests/` | `tests/unit/test_config.py`, `test_chunking_schemas.py`, `test_chunkers.py`, `test_reranker.py`, `test_hydration.py`, `test_arena.py`, `test_retrieval_api.py` | Comprehensive unit test coverage |

## 2. Ordered Implementation Checklist
- [x] **1.** Clean up dead settings and add `retrieval_rerank_pool_multiplier` / `retrieval_min_rerank_pool` (`src/chunk_me/core/config.py`, `.env.example`, `src/chunk_me/main.py`, `src/chunk_me/api/v1/retrieval.py`)
- [x] **2.** Extend `MarkdownConfig` and `SemanticConfig` with backward-compatible `compute_config_hash` (`src/chunk_me/schemas/chunking.py`)
- [x] **3.** Gate Markdown continuation `[section_path]` prefix & overlap and Semantic probe-window / fallback overlap (`src/chunk_me/services/chunkers/markdown.py`, `src/chunk_me/services/chunkers/semantic.py`)
- [x] **4.** Expose `FlashRankReranker` metadata, add `strict_only` FTS mode, `rerank_pool_size`, rerank telemetry, and fix `hydration_enabled` (`src/chunk_me/services/reranker.py`, `src/chunk_me/schemas/retrieval.py`, `src/chunk_me/services/retrieval.py`, `src/chunk_me/api/v1/retrieval.py`)
- [x] **5.** Align `top_k` bounds, add `rerank_pool_size`, fix `ArenaStreamRequest` single-side config mirroring, and add `run_eval` parity to `ArenaRetrySideRequest` / `ArenaService.stream_retry_side` (`src/chunk_me/schemas/arena.py`, `src/chunk_me/services/arena.py`)
- [x] **6.** Update frontend types and pipeline config utilities including `createCleanBaselineSideConfig` and missing customization pills (`frontend/src/api/types.ts`, `frontend/src/utils/pipelineConfig.ts`)
- [x] **7.** Update `StrategyForm.tsx` (`#####`/`######`, `separators`, Advanced Options) and `LeftPane.tsx` (HITL Clean Baseline toggle) (`frontend/src/components/left-pane/StrategyForm.tsx`, `frontend/src/components/left-pane/LeftPane.tsx`)
- [x] **8.** Update Arena controls, drawer, stream hook, and latency breakdown (`frontend/src/components/center-pane/PipelineConfigDrawer.tsx`, `ArenaControls.tsx`, `CenterArenaPane.tsx`, `useArenaStream.ts`, `frontend/src/components/right-pane/LatencyBreakdown.tsx`)
- [x] **9.** Add and update unit tests across config, chunking schemas, chunkers, reranker, hydration, retrieval API, and arena (`tests/unit/test_*.py`)
- [x] **10.** Run all quality gates (`ruff check`, `ruff format --check`, `mypy`, `pytest`, `npm run build`), mark checklist items complete, and commit cleanly on `feat/issue-1-baseline-first-configurability`

## 3. Verification Commands
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- **Canonical `config_hash` preservation:** Default values (`repeat_section_header=False`, `chunk_overlap=None`, `probe_window_threshold=None`, `probe_window_tokens=None`) must be omitted from the canonical payload in `compute_config_hash`.
- **Legacy `ArenaRun` JSONB compatibility:** New fields on `RetrievalTelemetry` and `SidePipelineConfig` must have defaults so stored runs validate cleanly under `extra="forbid"`.
- **`chunk_overlap=0` vs `None`:** Explicitly distinguish `0` (disable overlap) from `None` (auto heuristic) in chunker logic and hash computation.
- **TypeScript `strict: true`:** Every `SidePipelineConfig` construction site in `frontend/src/` must include `rerank_pool_size`.

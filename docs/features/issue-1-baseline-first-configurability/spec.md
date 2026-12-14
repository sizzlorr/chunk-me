# Feature Spec: Fix Hidden Pipeline Magic & Unconfigurable RAG Options (Baseline-First Audit)

- **ID:** `issue-1`
- **Source:** https://github.com/sizzlorr/chunk-me/issues/1 (#1)
- **Branch:** `feat/issue-1-baseline-first-configurability`
- **Date:** 2026-12-14

## 1. Objective
Eliminate unconfigurable hidden pipeline behavior across Markdown/Semantic chunking, FTS sparse fallback, and FlashRank reranking, close backend-to-UI parity gaps, and complete Baseline-First cleanup (1-click Clean Baseline presets/toggles, `hydration_enabled` accuracy, single-sided `config_a`/`config_b` mirroring, dead settings cleanup, `top_k` bounds alignment, and missing customization pills) while preserving backward-compatible `config_hash` digests and historical `ArenaRun` JSONB deserialization.

## 2. Scope & Non-Goals
- **In Scope:**
  - **Section 1 (Hidden Pipeline Magic):**
    - `MarkdownConfig.repeat_section_header: bool = False` & `MarkdownConfig.chunk_overlap: int | None = None`.
    - `SemanticConfig.probe_window_threshold: int | None = None`, `SemanticConfig.probe_window_tokens: int | None = None`, and `SemanticConfig.chunk_overlap: int | None = None`.
    - `FtsMode` `"strict_only"` mode in SQL CTEs, schemas, and Frontend Keyword Mode selector.
    - Configurable FlashRank rerank pool sizing (`Settings.retrieval_rerank_pool_multiplier`, `Settings.retrieval_min_rerank_pool`, plus per-request `rerank_pool_size: int | None = None`).
    - Reranker telemetry (`rerank_candidates`, `reranker_model`, `reranker_max_length`, `rerank_timed_out`) surfaced in `RetrievalTelemetry` and `LatencyBreakdown.tsx`.
  - **Section 2 (Backend-to-UI Parity):**
    - `RecursiveConfig.separators` editable in `StrategyForm.tsx` Advanced Options.
    - `MarkdownConfig.headers_to_split_on` expanded with `#####` and `######` toggles in `StrategyForm.tsx`.
    - `ArenaRetrySideRequest.run_eval: bool | None = None`, plus `config`, `temperature`, and `run_eval` forwarded from `useArenaStream.ts` / `CenterArenaPane.tsx` and respected in `ArenaService.stream_retry_side`.
  - **Section 3 (Baseline-First & Config-Drift Cleanup):**
    - 1-click **"Clean Baseline"** toggle in the Profiler HITL card (`LeftPane.tsx`).
    - 1-click **"Clean Baseline"** preset/button in `ArenaControls.tsx`, `CenterArenaPane.tsx`, and `PipelineConfigDrawer.tsx`.
    - Accurate `RetrievalTelemetry.hydration_enabled` (`False` when strategy is not `parent_child`).
    - Mirror single-sided `config_a` / `config_b` in `ArenaStreamRequest.validate_mode_and_models()` for `model_comparison` and `strategy_comparison`.
    - Remove dead `Settings.retrieval_default_top_k` and `Settings.retrieval_rrf_k`; align `top_k` max bound to `25` across schemas and UI.
    - Add shared non-default pills (`rrf_k`, `dense_weight`, `sparse_weight`, `candidate_multiplier`, `min_candidates`, `rerank_pool_size`, `strict_only`) in `frontend/src/utils/pipelineConfig.ts`.
- **Out of Scope / Non-Goals:**
  - Feature flags (explicitly disallowed).
  - Alembic DB schema migrations (none required; existing JSONB columns accept new defaulted fields cleanly).
  - Editing `docs/DEV_LOG.md` (deferred to `/ship`).

## 3. Functional Requirements
1. **FR-1 (Markdown Configurability):** `MarkdownHeaderChunker` must only prepend `[section_path]\n` to continuation sub-chunks when `repeat_section_header=True` (and `not strip_headers`), and use `chunk_overlap` when explicitly provided (otherwise `min(64, max_chunk_size // 8)`).
2. **FR-2 (Semantic Configurability):** `SemanticChunker` must respect `probe_window_threshold` (`None` -> 80, `0` -> disabled / per-sentence embeddings, `> 0` -> custom threshold), `probe_window_tokens` (`None` -> auto `max(48, min(96, min_chunk_size // 2))`), and `chunk_overlap` (`None` -> auto `min(64, max_chunk_size // 8)` when splitting by `max_chunk_size`).
3. **FR-3 (Strict-Only FTS):** `FtsMode` must support `"strict_only"`, `"strict_with_or_fallback"`, and `"always_or"`. Under `"strict_only"`, `HybridRetrievalService` must not execute relaxed `OR` fallback rewriting.
4. **FR-4 (Rerank Pool Sizing & Telemetry):** `RetrieveRequest` and `SidePipelineConfig` accept optional `rerank_pool_size: int | None` (1–200), falling back to `max(top_k * settings.retrieval_rerank_pool_multiplier, settings.retrieval_min_rerank_pool)`. `RetrievalTelemetry` records `rerank_candidates`, `reranker_model`, `reranker_max_length`, and `rerank_timed_out`.
5. **FR-5 (Hydration Telemetry Accuracy):** `RetrievalTelemetry.hydration_enabled` must be `True` only when `hydrate_parents=True` AND `index_row.strategy == "parent_child"`.
6. **FR-6 (Arena Config Mirroring & Retry Parity):** `ArenaStreamRequest` mirrors a single provided `config_a` or `config_b` to both sides in `model_comparison` and `strategy_comparison`. `ArenaRetrySideRequest` supports `run_eval: bool | None`; `ArenaService.stream_retry_side` honors explicit `run_eval`, infers when omitted (`run.eval_result is not None` or prior error on either side), and clears stale `eval_result` when `run_eval=False`. Frontend `retrySide` sends `config`, `temperature`, and `run_eval`.
7. **FR-7 (UI Parity & Baseline Controls):** `StrategyForm.tsx` supports `#####`/`######`, `separators`, and Advanced Options for Markdown/Semantic. `LeftPane.tsx`, `PipelineConfigDrawer.tsx`, `ArenaControls.tsx`, and `LatencyBreakdown.tsx` expose Clean Baseline controls, `strict_only`, `rerank_pool_size`, `top_k` max `25`, customization pills, and rerank telemetry.

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** All new chunking fields default to baseline-safe values (`repeat_section_header=False`, `chunk_overlap=None`, `probe_window_threshold=None`, `probe_window_tokens=None`) and are omitted from `compute_config_hash()` when at their defaults so pre-existing default indexes keep identical SHA-256 hashes. Clean Baseline presets allow 1-click benchmarking without hidden transformations.
- **Async / Concurrency:** FlashRank continues running via `asyncio.to_thread` bounded by `asyncio.timeout(self._rerank_timeout_seconds)`.
- **Auth & Isolation:** All endpoints preserve Bearer JWT auth and `is_demo=True OR session_id == current_session.session_id` scoping.
- **Observability:** Existing Langfuse spans/traces remain intact and automatically capture updated telemetry payloads.
- **Stack Guardrails:** No `litellm`, `torch`, `sentence-transformers`, `EventSource`, cookie auth, or `os.environ` in app logic.

## 5. API, Schema & Database Contracts
- **Backend Schemas (`src/chunk_me/schemas/`):**
  - `chunking.py`: `MarkdownConfig` (`repeat_section_header`, `chunk_overlap`), `SemanticConfig` (`probe_window_threshold`, `probe_window_tokens`, `chunk_overlap`), `compute_config_hash`.
  - `retrieval.py`: `FtsMode` (`"strict_only"` added), `RetrieveRequest.rerank_pool_size`, `RetrievalTelemetry` (`rerank_candidates`, `reranker_model`, `reranker_max_length`, `rerank_timed_out`).
  - `arena.py`: `SidePipelineConfig` (`top_k <= 25`, `rerank_pool_size`), `ArenaStreamRequest` (`top_k <= 25`, symmetric config mirroring), `ArenaRetrySideRequest` (`run_eval: bool | None = None`).
- **API Endpoints (`src/chunk_me/api/v1/`):**
  - `retrieval.py`: Wire `Settings.retrieval_rerank_pool_multiplier` & `Settings.retrieval_min_rerank_pool`; forward `payload.rerank_pool_size`.
  - `arena.py`: Automatically validates updated `ArenaStreamRequest` and `ArenaRetrySideRequest`.
- **Database / Alembic:** None required (`ArenaRun` JSONB and `DocumentIndex.config` JSONB handle defaulted optional fields backward-compatibly).
- **Frontend Types & UI (`frontend/src/api/types.ts`, `frontend/src/`):**
  - Strict 1:1 parity in `types.ts`, `pipelineConfig.ts`, `StrategyForm.tsx`, `LeftPane.tsx`, `PipelineConfigDrawer.tsx`, `ArenaControls.tsx`, `CenterArenaPane.tsx`, `useArenaStream.ts`, and `LatencyBreakdown.tsx`.

## 6. Edge Cases & Failure Modes
- **Legacy `config_hash` Drift:** Omitting new fields at default values in `compute_config_hash` prevents re-hashing existing indexes.
- **Legacy `ArenaRun` JSONB Deserialization:** Defaulting new `RetrievalTelemetry` and `SidePipelineConfig` fields avoids Pydantic `extra="forbid"` validation failures on stored runs.
- **Zero-overlap vs Auto-overlap:** `chunk_overlap=0` must be treated distinctly from `chunk_overlap=None` (auto), both in chunkers and `compute_config_hash`.
- **FlashRank Timeout:** On `TimeoutError`, `rerank_timed_out=True`, `reranker_enabled=False`, `rerank_candidates=len(pool)`, and results fall back cleanly to RRF ordering.
- **Strict-Only Empty Sparse Hits:** When `fts_mode="strict_only"`, `relaxed_query_text=""` and `allow_or_fallback=False`, returning 0 sparse hits rather than silently rewriting to `OR`.

## 7. Acceptance Criteria
- [x] Every hidden pipeline transformation in Section 1 is opt-in/parameter-controlled (in `config_hash` / `ArenaRun` params / `RetrievalTelemetry`) or cleanly disableable.
- [x] Frontend `StrategyForm.tsx`, `PipelineConfigDrawer.tsx`, `LatencyBreakdown.tsx`, and `frontend/src/api/types.ts` match backend Pydantic schemas.
- [x] Existing `config_hash` digests for default `MarkdownConfig()` and `SemanticConfig()` are preserved.
- [x] Section 3 cleanup items (HITL Clean Baseline toggle, Arena Clean Baseline preset, `hydration_enabled` accuracy, `resolved_configs` mirroring, dead settings removal, `top_k` bounds alignment, and missing customization pills) are complete.
- [x] All quality gates pass: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, `cd frontend && npm run build`.

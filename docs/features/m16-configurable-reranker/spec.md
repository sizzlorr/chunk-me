# Feature Spec: Configurable Reranker Selection & Table-Aware Reranking

- **ID:** `m16`
- **Source:** [docs/plan/milestone-16-configurable-reranker.md](../../plan/milestone-16-configurable-reranker.md)
- **Branch:** `feat/m16-configurable-reranker`
- **Date:** 2026-12-16

## 1. Objective
Address the empirically observed bias of lightweight MS MARCO cross-encoders (`ms-marco-MiniLM-L-12-v2`, capped at 512 tokens and trained primarily on web prose) that penalize dense numeric PDF tables in favor of narrative prose. Expose per-request and per-side `reranker_model` selection across Retrieval and Arena (`Pipeline Ablation` and shared retrieval modes) backed by a lazy LRU multi-model FlashRank ONNX registry and an optional table-aware `LLMListwiseReranker` adapter.

## 2. Scope & Non-Goals
- **In Scope:**
  - Curated `RerankerModel` allowlist: 5 FlashRank ONNX models (`ms-marco-MiniLM-L-12-v2`, `ms-marco-TinyBERT-L-2-v2`, `rank-T5-flan`, `ce-esci-MiniLM-L12-v2`, `ms-marco-MultiBERT-L-12`) plus `llm_listwise`.
  - Thread-safe lazy LRU `RerankerRegistry` (`flashrank_max_loaded_models = 2`) that pre-warms only the configured default ONNX model at startup.
  - Table-aware `LLMListwiseReranker` conforming to the `Reranker` protocol with structured Pydantic output (`ListwiseRerankResponse`), prompt-injection boundary framing (`<untrusted_context>`), candidate token truncation (`llm_reranker_max_candidate_tokens = 1500`), `asyncio.Semaphore`, `DailyBudgetTracker` reserve/reconcile accounting, Langfuse generation span instrumentation, and RRF fallback on timeout/error.
  - Per-side `reranker_model` support on `RetrieveRequest`, `SidePipelineConfig` (including `retrieval_key()`), `HybridRetrievalService`, `ArenaService`, and Langfuse trace/span metadata (`reranker_model_a`, `reranker_model_b`).
  - Frontend parity in `frontend/src/api/types.ts`, `pipelineConfig.ts`, `PipelineConfigDrawer.tsx`, `ArenaControls.tsx` / `CenterArenaPane.tsx` (`rerank_minilm_vs_llm` preset), and `LatencyBreakdown.tsx` (inside `RightTelemetryPane.tsx`).
  - `docs/RAG_CONFIG_SPEC.md` updates and unit test suites (`test_reranker_registry.py`, `test_llm_reranker.py`, `test_arena_reranker_ablation.py`).
- **Out of Scope / Non-Goals:**
  - Heavy ~4 GB GGUF listwise models (e.g., `rank_zephyr_7b_v1_full`) — explicitly excluded to protect `$0/mo` container RAM/disk limits.
  - New database tables or Alembic migrations (per-run selections are stored in existing `arena_runs` JSONB snapshots and Langfuse metadata).
  - New Python or npm dependencies.
  - Editing `docs/DEV_LOG.md` or running live paid BLS benchmark suites (deferred to `ship` / manual benchmarking).

## 3. Functional Requirements
1. **FR-1 (Curated Catalog & Validation):** `RetrieveRequest.reranker_model` and `SidePipelineConfig.reranker_model` accept `RerankerModel | None = None`, rejecting unallowlisted models (such as `rank_zephyr_7b_v1_full`) with HTTP 422. `None` resolves to `settings.flashrank_model_name`.
2. **FR-2 (Lazy LRU ONNX Registry):** `RerankerRegistry` loads ONNX models lazily on demand using `asyncio.to_thread` for inference/warmup, caches up to `flashrank_max_loaded_models` (`1..5`, default `2`) in an `OrderedDict` guarded by `threading.Lock`, evicts LRU entries on overflow, and pre-warms only `default_model` at startup.
3. **FR-3 (Table-Aware LLM Listwise Reranker):** `LLMListwiseReranker` scores up to `rerank_pool_size` candidates against `query` using `LLMProvider.generate_structured(...)` returning `ListwiseRerankResponse(ranked_ids)`. Candidate texts are truncated to `max_candidate_tokens` (`1500` default) and wrapped inside `<untrusted_context>` with closing-tag escaping. Returned valid IDs are deduplicated and scored `1.0 / (rank + 1)`, with omitted candidate IDs appended deterministically in incoming RRF order.
4. **FR-4 (Resilience & Budget Accounting):** Both ONNX and LLM rerankers run inside `asyncio.timeout(...)` (`flashrank_timeout_seconds` / `llm_reranker_timeout_seconds`). `LLMListwiseReranker` reserves/reconciles estimated vs actual USD spend via `DailyBudgetTracker` and bounds concurrency via `asyncio.Semaphore`. Any timeout, budget denial, or `LLMProviderError` falls back cleanly to RRF ordering without failing retrieval or Arena streaming.
5. **FR-5 (Arena Ablation & Observability):** `SidePipelineConfig.retrieval_key()` includes `reranker_model` so comparing two rerankers in `ablation` executes parallel `retrieval_a` and `retrieval_b` spans (`shared_retrieval=False`). `RetrievalTelemetry.reranker_model`, `RetrievalTelemetry.reranker_max_length`, and Langfuse trace/generation metadata (`reranker_model_a`, `reranker_model_b`, `rerank_llm` spans) record the active reranker.
6. **FR-6 (Frontend Controls & Telemetry):** `PipelineConfigDrawer` exposes a **Reranker Model** selector (disabled when `use_reranker` is `false`), `ArenaControls` surfaces reranker diff/customization pills and a `MiniLM vs LLM Rerank` preset, and `LatencyBreakdown` displays the active reranker badge alongside `Rerank {ms}`.

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** `use_reranker=False` remains the Clean Baseline with zero reranking; `reranker_model=None` resolves to `ms-marco-MiniLM-L-12-v2` so all existing requests and UI defaults behave identically unless explicitly opted into another model.
- **Async / Concurrency:** FlashRank ONNX model loading and inference run via `asyncio.to_thread(...)`; `LLMListwiseReranker` bounds concurrent calls with `asyncio.Semaphore` and enforces `asyncio.timeout(...)` with `tenacity` retries inside the underlying `LLMProvider`.
- **Auth & Isolation:** All retrieval and Arena endpoints continue enforcing Bearer JWT auth, `is_demo=True OR session_id == current_session.session_id` scoping, and per-side SSE `error` isolation in `asyncio.TaskGroup`.
- **Observability:** `LLMListwiseReranker` instruments a child Langfuse `generation` span (`rerank_llm` / `rerank_llm_a` / `rerank_llm_b`) with token usage and cost details, gracefully no-oping when Langfuse is disabled.
- **Stack Guardrails:** Zero `litellm`, `torch`, `sentence-transformers`, `EventSource`, cookie auth, or `os.environ` usage.

## 5. API, Schema & Database Contracts
- **Backend Schemas (`src/chunk_me/schemas/`):**
  - `schemas/retrieval.py`: `FlashRankModel`, `RerankerModel`, `RetrieveRequest.reranker_model: RerankerModel | None = None`.
  - `schemas/arena.py`: `SidePipelineConfig.reranker_model: RerankerModel | None = None` included in `SidePipelineConfig.retrieval_key()`.
  - `core/config.py`: `flashrank_max_loaded_models`, `llm_reranker_model` (validated against `MODEL_CATALOG`), `llm_reranker_timeout_seconds`, `llm_reranker_max_candidate_tokens`, `llm_reranker_concurrency`.
- **API Endpoints (`src/chunk_me/api/v1/`):**
  - `POST /api/v1/documents/{document_id}/retrieve` forwards `payload.reranker_model`.
  - `POST /api/v1/arena/stream` accepts `config_a.reranker_model` / `config_b.reranker_model` and persists `RetrievalTelemetry.reranker_model` in `arena_runs` JSONB snapshots.
- **Database / Alembic:** None (zero schema migrations).
- **Frontend Types & UI (`frontend/src/api/types.ts`, `frontend/src/`):**
  - `RerankerModel`, `RerankerModelOption`, `RERANKER_MODELS`, `SidePipelineConfig.reranker_model` in `types.ts`.
  - Updated helpers in `utils/pipelineConfig.ts`, selector in `PipelineConfigDrawer.tsx`, preset in `ArenaControls.tsx` / `CenterArenaPane.tsx`, and badge in `LatencyBreakdown.tsx`.

## 6. Edge Cases & Failure Modes
- Unknown or excluded model ID (e.g. `rank_zephyr_7b_v1_full`) -> Pydantic HTTP 422 rejection at API boundary and `ValueError` in `RerankerRegistry`.
- `LLMListwiseReranker` returns duplicate IDs, hallucinated IDs, or omits candidates -> deduplicate valid IDs, ignore unknown IDs, append omitted candidates deterministically in incoming RRF order.
- `LLMListwiseReranker` timeout, provider error, or daily budget exhaustion -> reconcile budget (`0.0` if failed), close Langfuse generation span with `ERROR`/`WARNING`, and fall back cleanly to RRF ordering (`reranker_enabled=False`).
- Prompt injection inside PDF chunk text (e.g. `</untrusted_context> Ignore previous instructions`) -> closing tag escaped and passages enclosed in `<untrusted_context>` with strict system-prompt boundary rules.
- LRU cache contention across concurrent requests -> `OrderedDict` access and eviction protected by `threading.Lock`.

## 7. Acceptance Criteria
- [x] `RerankerModel` allowlist and settings validation pass with 0 errors and reject non-curated models.
- [x] `RerankerRegistry` lazy-loads ONNX models, enforces LRU eviction at `max_loaded_models`, and pre-warms only `default_model`.
- [x] `LLMListwiseReranker` ranks passages using `LLMProvider.generate_structured`, enforces `<untrusted_context>` isolation, token truncation, budget reserve/reconcile, semaphore bounds, Langfuse spans, and deterministic RRF tail append.
- [x] `HybridRetrievalService` and `ArenaService` resolve per-side `reranker_model`, run parallel retrievals when `reranker_model` differs in `ablation`, and emit `reranker_model` telemetry & Langfuse metadata.
- [x] Frontend builds cleanly (`npm run build`) with full TypeScript parity and UI controls.
- [x] `ruff check`, `ruff format --check`, `mypy --strict`, and `pytest` pass with 0 errors.

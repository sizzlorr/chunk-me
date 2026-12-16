← [Master Plan](../PLAN.md) · [Prev: M15](milestone-15-figure-vision-indexing.md) · [Next: M17](milestone-17-permission-aware-rag.md)

# Milestone 16: Configurable Reranker Selection & Table-Aware Reranking

### Goal & Scope
Address the empirically observed bias of lightweight MS MARCO cross-encoders (`ms-marco-MiniLM-L-12-v2`, capped at 512 tokens and trained primarily on web prose) that penalize dense numeric PDF tables in favor of narrative prose. Expose per-side **`reranker_model`** selection across Retrieval and **Arena `Pipeline Ablation`** while preserving the **Baseline-First** invariant (`use_reranker=False` remains the Clean Baseline; `reranker_model=None` defaults to `ms-marco-MiniLM-L-12-v2`):

1. **Multi-Model Local FlashRank ONNX Registry (`RerankerRegistry`)**:
   - Expose curated ONNX models already supported by the installed `flashrank` package:
     - `ms-marco-MiniLM-L-12-v2` *(default — fast prose cross-encoder, pre-baked in Docker)*
     - `ms-marco-TinyBERT-L-2-v2` *(ultra-lightweight ~4 MB latency baseline)*
     - `rank-T5-flan` *(Flan-T5 ONNX ~110 MB — stronger zero-shot generalization on non-prose passages)*
     - `ce-esci-MiniLM-L12-v2` *(trained on ESCI structured attribute/product matching)*
     - `ms-marco-MultiBERT-L-12` *(multilingual ONNX for non-English documents)*
   - Explicitly exclude ~4 GB GGUF models (e.g., `rank_zephyr_7b_v1_full`) to protect `$0/mo` container RAM/disk limits.
   - Keep extra ONNX models **lazy-loaded with a bounded in-memory LRU cache (`flashrank_max_loaded_models: int = 2`)** so experimenting locally with heavier models like `rank-T5-flan` does not inflate cold-start memory in `$0/mo` production hosting (only the configured default model is pre-warmed at startup).
2. **Optional Table-Aware LLM Listwise Reranker (`llm_listwise`)**:
   - Implement a `LLMListwiseReranker` conforming to the existing `Reranker` protocol using `LLMProvider` (defaulting to a fast catalog model such as `gemini-3.5-flash-lite` or `qwen/qwen3.7-flash`) with a strict Pydantic structured output returning ranked candidate IDs.
   - Eliminates the 512-token truncation ceiling and prose-only bias on wide Markdown/Key-Value PDF tables, while enforcing `asyncio.Semaphore`, `asyncio.timeout`, `DailyBudgetTracker` reserve/reconcile accounting, prompt-injection boundary framing, and Langfuse generation span instrumentation.

### Dependencies
- **Zero new backend or frontend packages:** Reuses already-installed `flashrank`, `google-genai`, `openai`, and Pydantic v2.
- **Zero database migrations:** Per-run `reranker_model` choices are carried on `RetrieveRequest`, `SidePipelineConfig`, `RetrievalTelemetry`, and existing `arena_runs` JSONB snapshots / Langfuse trace metadata.

### File Tree
```text
chunk_me/
├── docs/
│   └── RAG_CONFIG_SPEC.md                    # Document reranker_model catalog, LRU cache cap & LLM listwise trade-offs
├── src/chunk_me/
│   ├── core/
│   │   └── config.py                         # Add flashrank_max_loaded_models=2 & llm_reranker_default_model settings
│   ├── schemas/
│   │   ├── retrieval.py                      # Add RerankerModel literal/catalog, RetrieveRequest.reranker_model & RetrievalTelemetry.reranker_model
│   │   └── arena.py                          # Add SidePipelineConfig.reranker_model & include in retrieval_key()
│   ├── services/
│   │   ├── reranker.py                       # Add CURATED_RERANKER_MODELS, thread-safe LRU RerankerRegistry & LLMListwiseReranker adapter
│   │   ├── retrieval.py                      # Resolve per-request reranker from registry/LLM adapter; emit reranker_model in telemetry
│   │   └── arena.py                          # Pass reranker_model per side, log reranker_model_a/b in Langfuse & Arena retrieval snapshots
│   ├── api/v1/
│   │   └── retrieval.py                      # Thread payload.reranker_model & budget/LLM wiring into HybridRetrievalService
│   └── main.py                               # Initialize RerankerRegistry with LRU cap and pre-warm only default ONNX model
├── frontend/src/
│   ├── api/types.ts                          # Mirror RerankerModel, RERANKER_MODELS metadata & SidePipelineConfig.reranker_model
│   ├── utils/pipelineConfig.ts               # Default reranker_model=null; helper labels for diff pills
│   └── components/
│       ├── center-pane/
│       │   ├── PipelineConfigDrawer.tsx      # Add Reranker Model selector (enabled when use_reranker=true) with table/latency hints
│       │   └── ArenaControls.tsx             # Surface reranker_model in ablation diff pills + optional "MiniLM vs RankT5/LLM" preset
│       └── right-pane/
│           └── RightTelemetryPane.tsx        # Display active reranker_model alongside rerank_ms & rerank_candidates
└── tests/
    └── unit/
        ├── test_reranker_registry.py         # Curated model allowlist, lazy load, LRU eviction order & thread-safety tests
        ├── test_llm_reranker.py              # Structured output ranking, malformed ID guard, budget tracking & timeout RRF fallback
        └── test_arena_reranker_ablation.py   # Side A vs Side B divergent reranker_model retrieval_key & Langfuse metadata tests
```

### Core Components & Contracts

1. **Curated Reranker Catalog & Settings (`core/config.py`, `schemas/retrieval.py`)**:
   - Define `RerankerModel = Literal["ms-marco-MiniLM-L-12-v2", "ms-marco-TinyBERT-L-2-v2", "rank-T5-flan", "ce-esci-MiniLM-L12-v2", "ms-marco-MultiBERT-L-12", "llm_listwise"]`.
   - Expose `flashrank_max_loaded_models: int = Field(default=2, ge=1, le=5)` and `llm_reranker_model: str = "gemini-3.5-flash-lite"` in `Settings` (validated against `MODEL_CATALOG`).
   - Add `reranker_model: RerankerModel | None = None` to `RetrieveRequest` and `SidePipelineConfig` (`None` resolves to `settings.flashrank_model_name`, preserving backwards-compatible payloads).

2. **Thread-Safe Lazy LRU `RerankerRegistry` (`services/reranker.py`)**:
   - Store loaded `FlashRankReranker` instances in an `OrderedDict[str, FlashRankReranker]` guarded by a `threading.Lock` (or `asyncio.Lock` around `get_or_create`), evicting the least-recently-used model when `len(cache) > max_loaded_models`.
   - Keep `warmup()` strictly scoped to the configured default model (`ms-marco-MiniLM-L-12-v2`) so `$0/mo` container startup does not download or load `rank-T5-flan` unless explicitly requested in a run.
   - Offload every ONNX `ranker.rerank(...)` call via `asyncio.to_thread(...)` inside `asyncio.timeout(rerank_timeout_seconds)`, falling back cleanly to RRF order on timeout.

3. **Table-Aware `LLMListwiseReranker` (`services/reranker.py`)**:
   - Accepts `(query, candidates, top_k)` and asks the configured fast `LLMProvider` for a strict Pydantic schema `ListwiseRerankResponse(ranked_ids: list[str])` over truncated/bounded passage previews (full candidate text up to e.g. `1500` tokens/candidate instead of MiniLM's 512-token limit).
   - Maps returned rank positions to monotonic scores `1.0 / (rank + 1)`, appends any omitted candidate IDs deterministically at the tail in incoming RRF order, and wraps provider calls with `asyncio.Semaphore`, `DailyBudgetTracker` reserve/reconcile, and `asyncio.timeout` RRF fallback.
   - Wraps candidate passages in `<untrusted_context>` boundary tags so embedded PDF text cannot hijack ranking instructions.

4. **Arena Ablation & Telemetry Integration (`schemas/arena.py`, `services/retrieval.py`, `services/arena.py`)**:
   - Include `reranker_model` in `SidePipelineConfig.retrieval_key()` so comparing two rerankers in **Pipeline Ablation** automatically executes independent `retrieval_a` and `retrieval_b` spans in parallel (`shared_retrieval=False`).
   - Emit effective `reranker_model` in `RetrievalTelemetry` and Langfuse trace/span metadata (`reranker_model_a`, `reranker_model_b`), allowing direct quality/latency/cost comparison in Langfuse and `RightTelemetryPane.tsx`.

5. **Frontend Controls (`PipelineConfigDrawer.tsx`, `ArenaControls.tsx`, `RightTelemetryPane.tsx`)**:
   - Add a **Reranker Model** `<select>` in `PipelineConfigDrawer.tsx` (disabled when `use_reranker` is `false`), showing concise trade-off tags (e.g., `MiniLM-L12 (Fast Default)`, `TinyBERT-L2 (Ultra-Fast)`, `Flan-T5 (Zero-Shot)`, `ESCI-MiniLM (Structured)`, `MultiBERT (Multilingual)`, `LLM Listwise (Table-Aware)`).
   - Surface `reranker_model` differences in `ArenaControls.tsx` ablation diff pills and display the active model name in `RightTelemetryPane.tsx` telemetry rows.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
2. `uv run pytest -v` -> all unit and integration tests pass (including `test_reranker_registry.py`, `test_llm_reranker.py`, and `test_arena_reranker_ablation.py`).
3. `cd frontend && npm run build` -> passes `tsc -b && vite build` with 0 errors.
4. **Arena `Pipeline Ablation` Benchmark (`data-tests/test-15-12/source.pdf`, BLS Employment Situation):**
   - Run clean 8-query A/B comparisons (`top_k=5` and `top_k=3`) benchmarking `ms-marco-MiniLM-L-12-v2` vs `rank-T5-flan` vs `llm_listwise` vs `use_reranker=False` on table-heavy queries (Q0, Q3, Q5) and prose queries (Q1, Q2, Q4), recording latency, cost, and relevancy deltas in `docs/DEV_LOG.md`.
5. Append Milestone 16 entry to `docs/DEV_LOG.md` and update `docs/RAG_CONFIG_SPEC.md`.

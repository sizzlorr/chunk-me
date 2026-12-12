← [Master Plan](../PLAN.md) · [Prev: M7](milestone-07-production-deployment.md) · [Next: M9](milestone-09-document-instructions.md)

# Milestone 8: Retrieval Near-Miss Inspector ("Cutoff Line"), Golden Eval Export & Langfuse Trace Enrichment

### Goal & Scope
1. **Retrieval Near-Miss Cutoff Inspector:** Surface retrieval candidates sitting just below the `top_k` cutoff line to diagnose recall gaps with zero extra DB, embedding, or LLM cost.
2. **Golden Evaluation Export:** Bridge live Arena testing with automated DeepEval regression testing via a one-click client-side `golden_dataset.json` exporter.
3. **Full Arena Trace Enrichment for Langfuse JSON/CSV Export:** Enrich the `arena_run` root trace and `retrieval_*` spans in Langfuse with full experiment configs, retrieved chunks, near-miss candidates, responses, metrics, and Judge verdicts so complete single-run JSON and multi-run CSV reports can be exported directly from Langfuse Cloud.

### Dependencies
- Zero new backend or frontend dependencies (zero DB migrations, zero extra LLM calls).

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── schemas/
│   │   ├── retrieval.py                      # Add near_miss_chunks to RetrieveResponse
│   │   └── arena.py                          # Add near_miss_chunks to RetrievalSnapshot (backward-compatible)
│   └── services/
│       ├── retrieval.py                      # Return top_k chunks + near_miss_chunks (next 3 runner-ups)
│       └── arena.py                          # Emit/persist near_miss_chunks & enrich Langfuse trace/retrieval spans
├── frontend/src/
│   ├── api/types.ts                          # Mirror optional/default near_miss_chunks on RetrieveResponse/Snapshot
│   └── components/
│       ├── center-pane/
│       │   ├── ArenaRunCard.tsx              # "Export Eval Case" action on completed Arena cards
│       │   └── ExportEvalModal.tsx           # Client-side golden_dataset.json preview, fact chips & Copy/Download
│       └── right-pane/
│           └── ChunksInspector.tsx           # Visual Top-K Cutoff divider + dimmed runner-up cards
└── tests/unit/
    ├── test_reranker.py                      # Verify near-miss candidate splitting with and without FlashRank
    └── test_arena.py                         # Verify RetrievalSnapshot near-miss emission & enriched Langfuse trace payloads
```

### Core Components & Contracts
1. **Retrieval Near-Miss Cutoff (`services/retrieval.py`, `schemas/retrieval.py`, `schemas/arena.py`)**:
   - `_apply_reranking()` already scores a hydrated pool (`>= 20` candidates) before slicing to `top_k`: pass `top_k + near_miss_k` (default `near_miss_k = 3`, bounded by pool size) to the reranker / RRF fallback at zero extra DB, embedding, or FlashRank pass cost.
   - Split cleanly into `chunks = ranked[:top_k]` (injected into the LLM prompt, citation audit `[1..top_k]`, and LLM-as-a-Judge) and `near_miss_chunks = ranked[top_k : top_k + near_miss_k]`.
   - Add `near_miss_chunks: list[RetrievedChunk] = Field(default_factory=list)` to `RetrieveResponse` and `RetrievalSnapshot` so existing `ArenaRun` JSONB records deserialize seamlessly.

2. **Near-Miss Inspector UI (`ChunksInspector.tsx`)**:
   - Below the `top_k` list (in unified shared retrieval mode and tabbed Side A / Side B mode whenever `retrieval_b !== null` in `strategy_comparison` or `ablation` runs), render a dashed `Top-K Cutoff (excluded from LLM prompt)` divider followed by up to 3 dimmed runner-up chunk cards showing rank (`#k+1`, `#k+2`, ...), RRF / Rerank / Dense scores, `CopyButton`, and text preview.

3. **One-Click Export to Golden Evaluation Dataset (`ExportEvalModal.tsx`, `ArenaRunCard.tsx`)**:
   - 100% client-side modal opened from an **Export Eval Case** button on completed `ArenaRunCard` headers (zero extra LLM calls).
   - Outputs exact `tests/evals/golden_dataset.json` schema (`{ id, filename, query, expected_output, expected_facts }`):
     - Auto-generated slug `id` + active document `filename`.
     - Side A / Side B toggle for `expected_output` (pre-selected to the Judge's winner).
     - Editable `expected_facts` list with one-click insert chips extracted from cited chunks.
     - Iframe-safe **Copy JSON** (`CopyButton`/clipboard helper) and **Download `.json`** button.

4. **Full Arena Trace Enrichment for Langfuse JSON/CSV Export (`services/arena.py`)**:
   - **Root `arena_run` Trace `input`:** Log `{ query, document_id, mode, index_a_id, index_b_id, model_a, model_b, config_a, config_b }` so every run's exact ablation/comparison parameters are captured in Langfuse.
   - **`retrieval_shared` / `retrieval_a` / `retrieval_b` Span `output`:** Log full `RetrievalTelemetry` alongside serialized `RetrievedChunk` records (`chunks`) and `near_miss_chunks` **once** on the retrieval span (never duplicated onto `generation_*` or root trace payloads).
   - **`generation_a` / `generation_b` Spans:** Keep `input_data` compact (`query`, `chunk_count`, `chunk_ids`, `strict_citations`, `context_order`, `include_metadata_headers`) alongside existing `output=full_text`, `usage_details`, `cost_details`, `ttft_ms`, `total_ms`, `finish_reason`, and `error`.
   - **`llm_judge` Span & Scores:** Retain full `eval_result` output plus all 7 numeric/categorical scores (`faithfulness_{a,b}`, `relevancy_{a,b}`, `citation_accuracy_{a,b}`, `winner`).
   - **Root `arena_run` Trace `output`:** Log `{ response_a, response_b, metrics_a, metrics_b, eval_result }` so Langfuse's **Traces table CSV export** provides a complete 1-row-per-run comparison table and **single-trace JSON export** contains every span including retrieved and near-miss chunks.
   - **Payload Safety Guardrails:** Never serialize `Document.raw_text`, `Document.page_map`, or raw 768-dim `Chunk.embedding` vectors into Langfuse observations, keeping per-run trace payloads ~10–50 KB and safely below Langfuse's ~1 MB per-event cap.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
2. `uv run pytest -v` -> unit tests in `tests/unit/test_reranker.py` and `tests/unit/test_arena.py` verify `near_miss_chunks` splitting (with FlashRank enabled, disabled, and small pools), backward-compatible `RetrievalSnapshot` deserialization, and enriched Langfuse `arena_run` / `retrieval_*` payloads without duplicating chunk bodies onto `generation_*` spans or logging `raw_text`.
3. `cd frontend && npm run build` -> passes cleanly with 0 TypeScript errors.
4. Append Milestone 8 entry to `docs/DEV_LOG.md`.

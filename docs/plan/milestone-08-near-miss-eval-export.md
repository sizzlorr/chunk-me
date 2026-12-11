← [Master Plan](../PLAN.md) · [Prev: M7](milestone-07-production-deployment.md) · [Next: M9](milestone-09-document-instructions.md)

# Milestone 8: Retrieval Near-Miss Inspector ("Cutoff Line") & Golden Eval Export

### Goal & Scope
Surface near-miss retrieval candidates right below the `top_k` cutoff line to diagnose recall gaps with zero extra DB/embedding/LLM cost, and bridge live Arena testing with automated DeepEval regression testing via a one-click client-side Golden Eval Case exporter.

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
│       └── arena.py                          # Emit & persist near_miss_chunks in retrieval SSE/snapshot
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
    └── test_arena.py                         # Verify backward-compatible RetrievalSnapshot parsing & near-miss emission
```

### Core Components & Contracts
1. **Retrieval Near-Miss Cutoff (`services/retrieval.py`, `schemas/retrieval.py`, `schemas/arena.py`)**:
   - `_apply_reranking()` already scores a hydrated pool (`>= 20` candidates) before slicing to `top_k`: pass `top_k + near_miss_k` (default `near_miss_k = 3`, bounded by pool size) to the reranker / RRF fallback at zero extra DB, embedding, or FlashRank pass cost.
   - Split cleanly into `chunks = ranked[:top_k]` (injected into the LLM prompt, citation audit `[1..top_k]`, and LLM-as-a-Judge) and `near_miss_chunks = ranked[top_k : top_k + near_miss_k]`.
   - Add `near_miss_chunks: list[RetrievedChunk] = Field(default_factory=list)` to `RetrieveResponse` and `RetrievalSnapshot` so existing `ArenaRun` JSONB records deserialize seamlessly.
2. **Near-Miss Inspector UI (`ChunksInspector.tsx`)**:
   - Below the `top_k` list (in both unified Model mode and tabbed Strategy A/B mode), render a dashed `Top-K Cutoff (excluded from LLM prompt)` divider followed by up to 3 dimmed runner-up chunk cards showing rank (`#k+1`, `#k+2`, ...), RRF / Rerank / Dense scores, `CopyButton`, and text preview.
3. **One-Click Export to Golden Evaluation Dataset (`ExportEvalModal.tsx`, `ArenaRunCard.tsx`)**:
   - 100% client-side modal opened from an **Export Eval Case** button on completed `ArenaRunCard` headers (zero extra LLM calls).
   - Outputs exact `tests/evals/golden_dataset.json` schema (`{ id, filename, query, expected_output, expected_facts }`):
     - Auto-generated slug `id` + active document `filename`.
     - Side A / Side B toggle for `expected_output` (pre-selected to the Judge's winner).
     - Editable `expected_facts` list with one-click insert chips extracted from cited chunks.
     - Iframe-safe **Copy JSON** (`CopyButton`/clipboard helper) and **Download `.json`** button.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
2. `uv run pytest -v` -> unit tests verify `near_miss_chunks` splitting (with FlashRank enabled, disabled, and small pools) and backward compatibility of stored `ArenaRun` JSONB snapshots.
3. `cd frontend && npm run build` -> passes cleanly with 0 TypeScript errors.
4. Append Milestone 8 entry to `docs/DEV_LOG.md`.

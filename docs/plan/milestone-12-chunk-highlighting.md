← [Master Plan](../PLAN.md) · [Prev: M11](milestone-11-query-gen-batch-runner.md) · [Next: M13](milestone-13-profiler-calibration-hardening.md)

# Milestone 12: Client-Side Chunk Highlighting in ChunksInspector

### Goal & Scope
Add zero-latency, 100% client-side multi-layer text highlighting inside `ChunksInspector` (covering both `top_k` chunks and Milestone 8 `near_miss_chunks`) to make retrieval provenance, parent-child hydration boundaries, and citation grounding immediately visible without extra LLM, embedding, or database calls.

### Dependencies
- Zero backend changes, zero database migrations, zero extra runtime npm dependencies.
- Dev-only `vitest` in `frontend/package.json` (`devDependencies`) for unit testing the pure TypeScript highlighting engine (`IMP-09` aligned).

### File Tree
```text
chunk_me/
└── frontend/
    ├── package.json                                      # Add dev-only vitest + "test" script (if not yet configured)
    └── src/
        ├── api/
        │   └── types.ts                                  # Add optional citingClaim?: string on ActiveCitationPreview
        ├── utils/
        │   ├── chunkHighlighter.ts                       # Stopword/inflection tokenizer, child-span locator, citation scorer, segment merger
        │   └── chunkHighlighter.test.ts                  # Vitest unit suite covering all 3 layers & edge cases
        └── components/
            ├── center-pane/
            │   ├── StreamColumn.tsx                      # Extract citing sentence/clause for clicked [n] occurrence
            │   └── ArenaRunCard.tsx                      # Forward citingClaim in ActiveCitationPreview
            └── right-pane/
                └── ChunksInspector.tsx                   # 3-layer JSX renderer, layer toggle chips, inner auto-scroll, Expand/Collapse
```

### Core Components & Contracts

1. **Pure Client-Side Highlighting Engine (`frontend/src/utils/chunkHighlighter.ts`)**:
   - **Layer 1 — Matched Child Excerpt Span (`child_excerpt`):**
     - Locates `chunk.matched_excerpt` inside `chunk.content` using an exact `indexOf` match first, falling back to whitespace-normalized character-offset mapping (handling line-wrap differences and Milestone 8A contextual prefixes).
     - Returns `{ start, end, found }` so `ChunksInspector` can highlight the matched snippet inline and suppress the redundant separate `"Matched child:"` callout box whenever `found === true` (keeping the callout strictly as a fallback when `found === false`).
   - **Layer 2 — Sentence-Level Citation Grounding (`citation_grounding`, active on `[n]` click):**
     - Splits `chunk.content` into sentence offset spans `[start, end]`.
     - Tokenizes the clicked `citingClaim` and each candidate sentence using the shared stopword-filtered normalizer.
     - Scores each sentence using blended unigram recall + bigram overlap and selects the top **1–2** sentences exceeding a minimum confidence threshold (e.g., `>= 0.22`).
     - When no sentence meets the threshold (e.g., heavily paraphrased or synthesized answer), emits **no** false-positive sentence highlight and returns `lowConfidence: true` so the highlighted chunk card displays a subtle `"Paraphrased / low lexical overlap"` hint.
   - **Layer 3 — Query Keyword Highlights (`query_term`):**
     - Uses a zero-dependency English stopword set (~80 common words) and lightweight suffix/inflection normalization (`-ing`, `-ed`, `-ies`, `-es`, `-s` with safe minimum stem length so `"healing"` matches `"heal"` / `"heals"` / `"healed"`), while preserving short uppercase acronyms and alphanumeric codes (`T3`, `AI`, `RRF`, `k=60`).
     - Applied across both `top_k` retrieved chunks and Milestone 8 `near_miss_chunks`.
   - **Safe Multi-Layer Interval Merger:**
     - Converts all enabled `[start, end, layer]` intervals into sorted, non-overlapping `HighlightSegment`s (`{ text, childExcerpt, citationGrounding, queryTerm }`) rendered strictly via React JSX (`<span>` / `<mark>`) — zero `dangerouslySetInnerHTML` and zero unsafe regex construction.

2. **Occurrence-Exact Citing Claim Extraction (`StreamColumn.tsx`, `ArenaRunCard.tsx`, `api/types.ts`)**:
   - Extend `ActiveCitationPreview` in `frontend/src/api/types.ts` with `citingClaim?: string`.
   - Update `StreamColumn.tsx` citation linkification (`#cite-{num}`) so each `[n]` occurrence captures or resolves the surrounding sentence/clause where that specific `[n]` was clicked (handling repeated citations to `[n]` in different sentences of the same answer), forwarding `(citationNumber, citingClaim)` to `onCitationClick`.
   - Update `ArenaRunCard.tsx` `handleCitationClick` to attach `citingClaim` to `ActiveCitationPreview`.

3. **Layered `ChunksInspector` UX, Auto-Scroll & Expand (`ChunksInspector.tsx`)**:
   - **Composable Color-Coded Layers:**
     - *Matched Child span:* subtle indigo tint (`bg-indigo-500/15 border-b border-indigo-400/40`).
     - *Citation Grounding sentence:* emerald highlight (`bg-emerald-500/20 text-emerald-100 ring-1 ring-emerald-400/30`).
     - *Query Keywords:* warm amber `<mark>` (`bg-amber-400/25 text-amber-100 rounded-xs px-0.5`).
   - **Per-Layer Toggle Chips:** Compact `Child`, `Citation`, and `Query` filter chips in the `ChunksInspector` header (all `ON` by default) with active color dots and tooltips so users can isolate or combine layers at will.
   - **Inline Child Replacement:** Suppress the separate `"Matched child:"` callout box whenever `matched_excerpt` is matched inline inside `chunk.content`; keep it visible strictly as a fallback when unmatched.
   - **Inner Auto-Scroll + Expand/Collapse:**
     - Attach a ref to the highest-priority highlight inside the active chunk (`citation_grounding` first when `[n]` is clicked, otherwise `child_excerpt` on parent-hydrated chunks) and scroll it into view inside the `max-h-40` container.
     - Add a per-chunk **Expand / Collapse** toggle button so long parent passages can be inspected in full without the `max-h-40` height clamp.
   - **Near-Miss Coverage:** Apply Query Keyword and Matched Child layers to Milestone 8 `near_miss_chunks` as well so users can immediately see why a near-miss candidate ranked high or narrowly missed the cutoff.

### Verification Steps & Definition of Done
1. `cd frontend && npm test` -> Vitest unit suite passes for `chunkHighlighter.ts` (stopword/stemmer/acronym matching, exact & whitespace-normalized child-span mapping, sentence grounding threshold & paraphrased fallback, 3-layer overlapping segment merging, and special-character/HTML safety).
2. `cd frontend && npm run build` -> passes `tsc -b && vite build` with 0 TypeScript errors.
3. Backend checks (`uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`) remain untouched and green.
4. Manual UI check across `model_comparison`, `strategy_comparison`, and `ablation` runs (parent-hydrated chunks, repeated `[n]` clicks, long chunks with Expand/Collapse, and `near_miss_chunks`).
5. Append Milestone 12 entry to `docs/DEV_LOG.md`.

← [Master Plan](../PLAN.md) · [Prev: M10](milestone-10-vector-map.md) · [Next: M12](milestone-12-chunk-highlighting.md)

# Milestone 11: Synthetic Test Query Generator & Batch Evaluation Suite Runner

### Goal & Scope
Eliminate the blank-page problem with an on-demand stratified Synthetic Question Generator and enable multi-query regression experiments via a rate-limit-aware Sequential Batch Evaluation Suite Runner.

### Dependencies
- Zero new backend or frontend dependencies (zero new DB tables; client-orchestrated runner reuses `POST /api/v1/arena/stream`).

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── schemas/
│   │   ├── arena.py                          # Optional run_eval: bool = True on ArenaStreamRequest
│   │   └── query_generator.py                # SuggestedQuestion (5 categories), SuggestQuestionsRequest/Response
│   ├── services/
│   │   ├── query_generator.py                # Stratified 5-zone + hotspot sampler, Gemini->OpenRouter fallback & Redis cache
│   │   └── arena.py                          # Respect run_eval flag (skip LLM judge & llm_judge span when false)
│   └── api/v1/
│       └── documents.py                      # POST /api/v1/documents/{document_id}/suggest-questions
├── frontend/src/
│   ├── api/
│   │   ├── types.ts                          # SuggestedQuestion types + run_eval on ArenaStreamRequest
│   │   └── client.ts                         # suggestQuestions(documentId, options)
│   └── components/center-pane/
│       ├── ArenaControls.tsx                 # Compact "Batch" drawer toggle next to "Configure A / B"
│       ├── PipelineConfigDrawer.tsx          # "Run AI Judge" toggle next to AI Judge selector
│       ├── useArenaStream.ts                 # Expose streamError / HTTP 429 vs per-side error signals for batch auto-pause
│       ├── CenterArenaPane.tsx               # Empty-state + above-composer "Suggest Questions" bar, Batch toggle & pinned scorecard
│       ├── BatchRunnerPanel.tsx              # 3–10 query list / JSON import with filename filter / pacing / Pause-Resume-Skip-Stop
│       └── BatchScorecard.tsx                # Session-pinned scorecard (win/tie, latency, spend, judge scores, expected_facts %, MD/JSON export)
└── tests/unit/
    ├── test_query_generator.py               # Stratified sampling budget, 5 categories (incl. abstention_probe), Gemini->OpenRouter fallback, Redis (document_id, sha256) cache & auth
    └── test_arena.py                         # Verify run_eval=False skips _evaluate_and_score and llm_judge Langfuse span cleanly
```

### Core Components & Contracts
1. **On-Demand Synthetic Query Generator (`services/query_generator.py`, `api/v1/documents.py`)**:
   - Explicitly **on-demand only** (`POST /api/v1/documents/{document_id}/suggest-questions` with optional `force_refresh: bool = False`) — never auto-invoked on upload or document switch.
   - Builds a token-bounded **stratified sample** (~4.5k–6k chars / ~1.5k tokens: structural header/table summary + 5-zone head/mid/tail + code/table hotspot excerpts) so 50-page PDFs stay cheap while covering deep-document facts.
   - Single structured LLM call using `settings.profiler_model` (Gemini structured output, with automatic fallback to an available OpenRouter model if Gemini is unavailable) returning **5 categorized questions**: `fact_lookup`, `multi_chunk_synthesis`, `tail_retrieval`, `comparison`, plus **1 `abstention_probe`** (plausible out-of-scope question to test hallucination vs. honest abstention). Cached in Redis per `(document_id, sha256)` for 24h (decoupled from Milestone 9 `custom_instructions`).
   - Surfaced in both the Arena empty-state card and a compact chip above the bottom composer. Clicking a suggestion chip populates the Arena composer for optional edits before running; **Load into Batch** sends all 5 suggestions directly into the Batch Runner queue.

2. **Sequential Batch Evaluation Suite Runner (`ArenaControls.tsx`, `PipelineConfigDrawer.tsx`, `useArenaStream.ts`, `BatchRunnerPanel.tsx`, `BatchScorecard.tsx`)**:
   - Opened via a compact **`Batch`** toggle next to `Configure A / B` in `ArenaControls.tsx`. Client-orchestrated sequential execution over 3–10 queries reusing `useArenaStream` (`POST /api/v1/arena/stream`), avoiding reverse-proxy timeouts, requiring zero new DB tables, and preserving live SSE streaming plus normal Postgres `ArenaRun` history.
   - Supports `run_eval: bool = True` on `ArenaStreamRequest`: when `False`, `ArenaService` skips `_evaluate_and_score` completely (`eval_result = None`, zero `llm_judge` Langfuse span, zero judge RPM). The **Run AI Judge** toggle is exposed in both `BatchRunnerPanel` (default `On`) and `PipelineConfigDrawer` next to the AI Judge selector.
   - Accepts pasted multi-line prompts, Suggested Questions, or imported `.json` files (supporting both `golden_dataset.json` arrays and single exported case objects from Milestone 8's `ExportEvalModal`). Auto-filters imported JSON cases by the active document's `filename` when matches exist (showing skipped count) and computes a zero-LLM-cost client-side **`Expected Facts` hit-rate %** (case-insensitive substring match) for Side A vs. Side B whenever imported cases include `expected_facts`.
   - Provides inter-query pacing (`0s` / `3s` / `6s` selector for Gemini 15 RPM free-tier safety) and Pause / Resume / Skip / Stop controls. **Per-side SSE errors** record as completed runs on the scorecard, while **global errors** (HTTP `429` rate limit, daily budget cap, or network drop) **auto-pause** the batch at that exact query with a clear banner so users can wait and click **Resume** or **Skip** without wasting remaining queries.
   - Displays a **session-pinned Batch Summary Scorecard** (`BatchScorecard.tsx`) above the Arena feed until dismissed or replaced by a new batch, aggregating Side A vs. B win/tie counts, avg TTFT, avg latency, total USD spend, mean Faithfulness / Relevancy / Citation scores, and `Expected Facts` hit-rate % — with row-click selection into the Right Telemetry Pane and a compact **Copy Markdown / Download JSON** export action for benchmark reports and `DEV_LOG.md`.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest -v` -> all pass (covering stratified sampler budget, 5 categories including `abstention_probe`, Gemini->OpenRouter fallback, Redis `(document_id, sha256)` cache hit/miss, endpoint auth, and `run_eval=False` skipping `llm_judge`).
2. `cd frontend && npm run build` -> passes cleanly with 0 errors.
3. Append Milestone 11 entry to `docs/DEV_LOG.md`.

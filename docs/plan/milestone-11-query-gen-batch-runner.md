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
│   │   └── query_generator.py                # SuggestedQuestion, SuggestQuestionsRequest/Response
│   ├── services/
│   │   ├── query_generator.py                # Stratified head/middle/tail sampler + Gemini structured output + Redis cache
│   │   └── arena.py                          # Respect run_eval flag (skip LLM judge when false)
│   └── api/v1/
│       └── documents.py                      # POST /api/v1/documents/{document_id}/suggest-questions
├── frontend/src/
│   ├── api/
│   │   ├── types.ts                          # SuggestedQuestion types + run_eval on ArenaStreamRequest
│   │   └── client.ts                         # suggestQuestions(documentId, options)
│   └── components/center-pane/
│       ├── CenterArenaPane.tsx               # "Suggest Questions" bar + toggleable Batch Runner drawer
│       ├── BatchRunnerPanel.tsx              # 3–10 query list input / JSON import / pacing / Pause-Resume-Stop
│       └── BatchScorecard.tsx                # Aggregated win rates, avg TTFT/latency, total cost & avg judge scores
└── tests/unit/
    ├── test_query_generator.py               # Stratified head/mid/tail sampling budget, Redis cache hit/miss, endpoint auth
    └── test_arena.py                         # Verify run_eval=False skips judge stage cleanly
```

### Core Components & Contracts
1. **On-Demand Synthetic Query Generator (`services/query_generator.py`, `api/v1/documents.py`)**:
   - Explicitly **on-demand only** (`POST /api/v1/documents/{document_id}/suggest-questions` with optional `force_refresh: bool = False`) — never auto-invoked on upload or document switch.
   - Builds a token-bounded **stratified sample** (~4.5k–6k chars / ~1.5k tokens: structural header/table summary + head + middle + tail excerpts) so 50-page PDFs stay cheap while covering deep-document facts.
   - Single structured Gemini call (`settings.profiler_model`) returning 4–5 categorized questions (`fact_lookup`, `multi_chunk_synthesis`, `tail_retrieval`, `comparison`), cached in Redis per `(document_id, sha256, instructions_hash)` for 24h.
   - Clicking a suggestion chip populates the Arena composer; a **Load into Batch** button loads all suggestions into the Batch Runner.
2. **Sequential Batch Evaluation Suite Runner (`BatchRunnerPanel.tsx`, `BatchScorecard.tsx`)**:
   - Client-orchestrated sequential runner over 3–10 queries reusing `POST /api/v1/arena/stream` (avoids reverse-proxy timeouts, needs zero new DB tables, preserves live SSE streaming, per-side error isolation, and normal Postgres `ArenaRun` history).
   - Supports optional `run_eval: bool = True` on `ArenaStreamRequest` so generation-only benchmarks can halve API RPM.
   - Accepts pasted multi-line prompts, imported `.json` (`golden_dataset.json`-compatible arrays exported by Milestone 8), or Suggested Questions.
   - Provides inter-query pacing (`0s` / `3s` / `6s` selector for Gemini 15 RPM free-tier safety), Pause/Resume/Stop controls, live progress (`Query X / N`), and a pinned **Batch Summary Scorecard** aggregating Side A vs B win/tie counts, avg TTFT, avg latency, total USD spend, and mean Faithfulness/Relevancy/Citation scores (clicking any batch item selects its run in the Right Telemetry Pane).

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest -v` -> all pass.
2. `cd frontend && npm run build` -> passes cleanly with 0 errors.
3. Append Milestone 11 entry to `docs/DEV_LOG.md`.

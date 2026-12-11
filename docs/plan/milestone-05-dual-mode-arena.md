← [Master Plan](../PLAN.md) · [Prev: M4](milestone-04-profiler-frontend-shell.md) · [Next: M6](milestone-06-observability-evals.md)

# Milestone 5: Dual-Mode Parallel Arena, Multiplexed SSE & Chat UI (Part 2)

### Goal & Scope
Build the core side-by-side **Dual-Mode Arena** (comparing either **Model A vs Model B** or **Strategy A vs Strategy B**) with concurrent `asyncio.TaskGroup` streaming over a single multiplexed `POST` SSE endpoint, exact TTFT/token/USD cost accounting, inline clickable citations, and scrollable single-turn evaluation history.

### Dependencies
- **Backend (`uv add`):**
  - `openai>=1.58` (typed `AsyncOpenAI` client configured for OpenRouter `https://openrouter.ai/api/v1`, requesting `stream_options={"include_usage": True}`)
- **Frontend (`frontend/package.json`):**
  - `react-markdown`, `remark-gfm` (clean markdown rendering for Arena answers; custom citation badge `[1]` component)

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── services/
│   │   ├── llm/
│   │   │   ├── base.py              # Expand with stream() AsyncIterator[LLMStreamEvent] & ModelCatalog
│   │   │   ├── catalog.py           # Curated allowlist of Gemini + OpenRouter models & pricing/1M tokens
│   │   │   ├── gemini.py            # Async streaming + usage + TTFT + retries/timeouts
│   │   │   └── openrouter.py        # OpenRouterProvider (AsyncOpenAI + usage/cost extraction)
│   │   └── arena.py                 # ArenaService (model_comparison & strategy_comparison + TaskGroup SSE)
│   ├── schemas/
│   │   └── arena.py                 # ArenaStreamRequest, SSEEvent payloads, SideMetrics, ArenaRunRead
│   └── api/v1/
│       └── arena.py                 # POST /api/v1/arena/stream, GET /api/v1/arena/runs, GET /api/v1/models
└── frontend/src/components/center-pane/
    ├── CenterArenaPane.tsx          # Mode toggle, run history feed, prompt composer
    ├── ArenaControls.tsx            # Model A vs B / Strategy A vs B selectors + Rerank toggle + Top-K
    ├── ArenaRunCard.tsx             # Single-turn trial card (Query + Side A & Side B columns)
    ├── StreamColumn.tsx             # Live markdown stream, clickable [n] citations, TTFT/Tokens/Cost pills
    └── useArenaStream.ts            # Native fetch() ReadableStream SSE parser + AbortController
```

### Core Components & SSE Multiplexing Contract
1. **Two Arena Modes (`ArenaStreamRequest`)**:
   - `mode: "model_comparison"`: requires `document_id`, `index_a_id`, `model_a`, `model_b`. Executes **1 shared retrieval** via `HybridRetrievalService`.
   - `mode: "strategy_comparison"`: requires `document_id`, `index_a_id`, `index_b_id`, `model_a` (shared model used on both sides). Executes **2 parallel retrievals** via `asyncio.TaskGroup`.
2. **Grounded RAG Prompt & Citation Format**:
   - Context chunks injected as `[1] (Page X | Section Y)\n<content>`, `[2] ...`.
   - System prompt instructs the LLM to answer strictly from provided context and cite claims inline with `[1]`, `[2]` (never inventing indices).
3. **Multiplexed SSE Event Protocol (`POST /api/v1/arena/stream`)**:
   - `event: run_started` -> `{"run_id": "...", "mode": "...", "created_at": "..."}`
   - `event: retrieval` -> `{"side": "shared" | "a" | "b", "chunks": [...], "telemetry": {...}}`
   - `event: delta` -> `{"side": "a" | "b", "text": "..."}`
   - `event: metrics` -> `{"side": "a" | "b", "ttft_ms": 312.4, "total_ms": 1840.2, "input_tokens": 1420, "output_tokens": 385, "cost_usd": 0.00042}`
   - `event: error` -> `{"side": "a" | "b" | "global", "message": "..."}` (if Side A fails/times out, Side B finishes cleanly without crashing the `TaskGroup`)
   - `event: streams_done` -> `{"run_id": "..."}`
   - `event: eval_result` -> (stubbed/omitted in M5, populated live in Milestone 6)
   - `event: done` -> `{"run_id": "..."}`
4. **Persistence**:
   - Once both streams settle, persist the `ArenaRun` row in Postgres so `GET /api/v1/arena/runs?document_id=...` restores past trials on reload.

### Verification Steps & Definition of Done
1. Backend: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest` (unit tests with fake async-generator providers verifying concurrent `delta` interleaving, TTFT calculation, per-side error isolation, and both Arena modes).
2. Frontend: `cd frontend && npm run build` passes with 0 errors.
3. Manual verification: run both a `Model A vs B` query (e.g., Gemini Flash vs Claude/Llama via OpenRouter) and a `Strategy A vs B` query on a demo document; confirm concurrent token streaming, metrics badges, and clickable `[n]` citations.
4. Append Milestone 5 entry to `DEV_LOG.md`.

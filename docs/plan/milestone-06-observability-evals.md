← [Master Plan](../PLAN.md) · [Prev: M5](milestone-05-dual-mode-arena.md) · [Next: M7](milestone-07-production-deployment.md)

# Milestone 6: Observability (Langfuse), Live & Offline Evals & Telemetry UI (Part 3)

### Goal & Scope
Instrument the entire AI lifecycle with **Langfuse** tracing, add fast (<2–3s) live **LLM-as-a-Judge** + programmatic citation evaluation streamed over SSE, build an offline **DeepEval** golden-dataset `pytest` suite, and implement the Right Telemetry Pane in the React UI.

### Dependencies
- **Backend (`uv add`):**
  - `langfuse>=2.57` (or latest v3 SDK checked against installed package before coding)
  - `uv add --dev deepeval>=2.0` (kept in dev dependencies so production Docker image stays lean!)

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── observability/
│   │   ├── __init__.py
│   │   └── langfuse_client.py       # Safe no-op fallback when keys unset; trace/span/generation/score helpers
│   ├── services/
│   │   └── evaluator.py             # Programmatic [n] citation check + Gemini Flash structured LLM-as-a-Judge
│   └── schemas/
│       └── evals.py                 # SideEvalScore, ArenaEvalResult, CitationCheckResult
├── tests/
│   ├── unit/
│   │   └── test_evaluator.py        # Citation regex checks (valid, out-of-range, uncited) + judge schema
│   └── evals/
│       ├── golden_dataset.json      # 8–10 Q&A pairs + expected facts across the pre-seeded demo docs
│       └── test_rag_golden.py       # @pytest.mark.eval DeepEval Faithfulness & AnswerRelevancy suite
└── frontend/src/components/right-pane/
    ├── RightTelemetryPane.tsx       # Tabs/sections for Selected Run Telemetry & Session Benchmarks
    ├── LatencyBreakdown.tsx         # Embed / DB RRF / FlashRank waterfall bars
    ├── ChunksInspector.tsx          # Unified (Model mode) or Tabbed A/B (Strategy mode) chunks, raw vs reranked scores, citation highlight sync
    ├── EvalVerdictCard.tsx          # Winner badge, Faithfulness / Relevancy / Citation Accuracy bars, Judge reasoning
    └── SessionBenchmarks.tsx        # Aggregate wins, avg TTFT, avg cost, avg eval scores across session runs
```

### Core Components & Contracts
1. **Langfuse Tracing (`observability/langfuse_client.py`)**:
   - Root trace per `ArenaRun` (tagged with `mode`, `document_id`, `strategy`, `session_id`) containing child spans for `retrieval` (and `rerank`) plus generations for `model_a` and `model_b` (with token usage & cost), and the `llm_judge` span.
   - Profiler LangGraph runs traced via Langfuse callback/handler or explicit node spans.
   - Gracefully degrades to a typed no-op when `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` are unset (local tests & offline dev).
2. **Live Arena Evaluator (`services/evaluator.py`)**:
   - **Programmatic Citation Check**: parses all `[n]` references in Side A & Side B answers, verifies `1 <= n <= len(retrieved_chunks)`, detects hallucinated indices (`[99]`) and uncited factual answers.
   - **Structured `LLM-as-a-Judge`**: single fast call (or two parallel calls via `TaskGroup` with a strict 6s timeout) to `gemini-2.5-flash` returning `ArenaEvalResult`:
     - Per side: `faithfulness (0.0–1.0)`, `answer_relevancy (0.0–1.0)`, `citation_accuracy (0.0–1.0)`, `notes`.
     - Overall: `winner: Literal["a", "b", "tie"]`, `reasoning: str`.
   - Emitted on the still-open Arena SSE stream as `event: eval_result` right after `streams_done`, persisted on `ArenaRun.eval_result`, and logged as numeric Langfuse scores.
3. **Offline Golden Dataset Suite (`tests/evals/test_rag_golden.py`)**:
   - Marked `@pytest.mark.eval` and skipped by default unless `--run-evals` is passed (so `uv run pytest` remains fast and free of external LLM calls).
   - Evaluates the real `HybridRetrievalService` + `ArenaService` answer pipeline against `golden_dataset.json` using `DeepEval` (`FaithfulnessMetric`, `AnswerRelevancyMetric`, `ContextualPrecisionMetric`) with configurable pass thresholds.
4. **Citation Click-to-Highlight Sync**:
   - Clicking `[2]` in Side A or Side B (Center Pane) selects that run in the Right Telemetry Pane, switches to the corresponding chunk tab (in `strategy_comparison` mode), scrolls to Chunk `[2]`, and pulses a highlight ring.

### Verification Steps & Definition of Done
1. Backend: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest` -> all pass.
2. Eval suite smoke run: `uv run pytest --run-evals -m eval` passes against golden dataset (when Gemini key is present).
3. Frontend: `cd frontend && npm run build` passes cleanly.
4. Manual verification: submit an Arena query, verify live `eval_result` winner badge appears within ~2–3s of stream completion, click `[1]` citation to verify Right Pane chunk inspection & highlight sync, and inspect the trace in Langfuse Cloud (or local `--profile observability` Langfuse).
5. Append Milestone 6 entry to `DEV_LOG.md`.

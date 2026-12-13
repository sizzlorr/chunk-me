← [Master Plan](../PLAN.md) · [Prev: M8](milestone-08-near-miss-eval-export.md) · [Next: M10](milestone-10-vector-map.md)

# Milestone 9: Document-Level Custom Instructions (General Prompt)

### Goal & Scope
Allow users to attach persistent domain rules and formatting constraints to a document (applied to generation and LLM-as-a-Judge compliance grading without altering search queries), with a quick per-run Arena toggle, per-side `Prompt A vs. Prompt B` overrides in Pipeline Ablation mode, clean baseline benchmark isolation, run-card visibility, Langfuse tracing, and Golden Eval export.

### Dependencies
- Zero new backend or frontend dependencies (1 Alembic column migration on `documents`).

### File Tree
```text
chunk_me/
├── alembic/versions/
│   └── 0003_document_custom_instructions.py  # Nullable TEXT custom_instructions on documents
├── src/chunk_me/
│   ├── db/models.py                          # Document.custom_instructions mapped column
│   ├── schemas/
│   │   ├── documents.py                      # custom_instructions on DocumentSummary + UpdateInstructionsRequest
│   │   └── arena.py                          # custom_instructions on ArenaStreamRequest, per-side fields on SidePipelineConfig, benchmark filter/counts
│   ├── api/v1/
│   │   ├── documents.py                      # PATCH /api/v1/documents/{document_id}/instructions
│   │   └── arena.py                          # GET /api/v1/arena/benchmarks instructions_filter + baseline/prompted counts
│   └── services/
│       ├── arena.py                          # Per-side instruction resolution, subordinate system_prompt injection, config_a/config_b snapshotting, Langfuse inputs
│       └── evaluator.py                      # Evidence-first instruction_violations + relevancy cap; per-side Prompt A vs B & asymmetric grading
├── frontend/src/
│   ├── api/
│   │   ├── types.ts                          # Update DocumentSummary, SidePipelineConfig, ArenaStreamRequest & ArenaBenchmarksResponse
│   │   └── client.ts                         # updateDocumentInstructions() + instructionsFilter param on getArenaBenchmarks()
│   ├── utils/
│   │   └── pipelineConfig.ts                 # DEFAULT_SIDE_PIPELINE_CONFIG + Doc Rules / Prompt A vs B diff helpers
│   └── components/
│       ├── left-pane/
│       │   ├── LeftPane.tsx                  # Render DocumentInstructionsCard below IndexList
│       │   └── DocumentInstructionsCard.tsx  # Collapsible editor (Postgres for uploads; localStorage override + Reset for Demo docs) + grounding warning hint
│       ├── center-pane/
│       │   ├── ArenaControls.tsx             # "Doc Rules: On/Off" quick toggle chip when instructions exist
│       │   ├── PipelineConfigDrawer.tsx      # Per-side use_custom_instructions toggle + optional Prompt A / Prompt B override textareas in Ablation mode
│       │   ├── ArenaRunCard.tsx              # Compact "Doc Rules" / "Doc Rules: A only" / "Prompt A vs B" badge with per-side hover preview
│       │   ├── ExportEvalModal.tsx           # Include active per-side or shared custom_instructions in Golden Eval JSON export
│       │   └── CenterArenaPane.tsx           # Resolve & pass per-side overrides/flags; Rerun uses live doc rules & current drawer state
│       └── right-pane/
│           └── SessionBenchmarks.tsx         # All | Baseline | With Doc Rules filter + prompted-run count badge
└── tests/
    ├── unit/
    │   ├── test_documents.py                 # PATCH instructions validation (<= 2000 chars), session ownership, and Demo 403 protection
    │   ├── test_arena.py                     # Retrieval isolation, Prompt A vs B resolution, subordinate prompt injection, config_a/config_b snapshotting, Side Retry & Langfuse inputs
    │   └── test_evaluator.py                 # instruction_violations schema/capping, Prompt A vs B grading, & asymmetric Ablation symmetry
    └── integration/
        └── test_arena_benchmarks_db.py       # Benchmark SQL classification & instructions_filter backward compatibility with legacy NULL configs
```

### Core Components & Contracts
1. **Persistence & Demo Isolation (`0003_document_custom_instructions.py`, `api/v1/documents.py`)**:
   - Add nullable `custom_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)` on `Document` (no migration on `arena_runs`).
   - `PATCH /api/v1/documents/{document_id}/instructions` validates `<= 2000` characters, persists trimmed text (or `None` when cleared) for session-owned documents, and rejects `is_demo=True` documents with `HTTP 403 Forbidden`.
   - Demo documents (`is_demo=True`) start with empty `custom_instructions` by default; in the frontend, `DocumentInstructionsCard` stores session-local overrides in `localStorage` keyed by `document_id` with a *"Session-only (Demo doc)"* badge and a **Reset** button so users can test instructions safely without mutating shared demo records.

2. **Arena Modes, Per-Side Prompt Overrides & Run Snapshotting (`schemas/arena.py`, `services/arena.py`)**:
   - Add `use_custom_instructions: bool = True` and `custom_instructions: str | None = None` (trimmed, `max_length=2000`) to `SidePipelineConfig`, plus optional top-level `custom_instructions: str | None = None` (trimmed, `max_length=2000`) on `ArenaStreamRequest`.
   - **Per-side resolution precedence:**
     - If `side_cfg.use_custom_instructions` is `False` -> effective instructions are `None`.
     - If `side_cfg.use_custom_instructions` is `True` and `side_cfg.custom_instructions` is non-empty -> use that side's override prompt.
     - Otherwise (if `True` and side override is empty/`None`) -> fall back to the shared document baseline (`ArenaStreamRequest.custom_instructions`).
   - Enforce `config_a == config_b` in `model_comparison` and `strategy_comparison` (shared document baseline only), while allowing `ablation` mode to test either **Doc Rules ON vs. OFF** or **Prompt A vs. Prompt B** head-to-head over identical retrieved chunks (`retrieval_key()` excludes `use_custom_instructions` and `custom_instructions` so `retrieval_shared` stays deduplicated).
   - Snapshot each side's resolved effective `custom_instructions` (and `use_custom_instructions` flag) onto `arena_runs.config_a` / `arena_runs.config_b` JSONB. **Side Retry** replays that side's snapshotted prompt for fair comparison against the sibling side; full **Rerun** reads the document's live instructions and current drawer/toggle state.

3. **Retrieval Isolation & Prompt Injection (`services/arena.py`)**:
   - `HybridRetrievalService.retrieve()` continues receiving only the raw `query` — custom instructions never pollute embeddings or FTS queries.
   - `build_grounded_rag_prompt()` appends a delimited `Document Instructions` section at the end of `system_prompt`, framed as domain/formatting rules strictly subordinate to factual grounding and inline `[n]` citation rules (never invent facts outside retrieved passages).

4. **LLM-as-a-Judge Compliance & Ablation Symmetry (`services/evaluator.py`)**:
   - Add evidence-first `instruction_violations: list[str]` to internal `_SingleSideJudgeOutput` while keeping the 3 public metrics unchanged (`faithfulness`, `answer_relevancy`, `citation_accuracy`).
   - Apply a modest deterministic `answer_relevancy` cap on violations (`0.85` for 1 violation, `0.75` for 2+) without altering `faithfulness`, and surface violations in `notes`.
   - Pass each side's own resolved instructions (`custom_instructions_a`, `custom_instructions_b`) to `ArenaEvaluator` so both **Prompt A vs. Prompt B** and asymmetric **ON vs. OFF** Ablations grade each answer strictly against the instructions it actually received.

5. **Clean, Backward-Compatible Benchmark Stats (`api/v1/arena.py`, `schemas/arena.py`, `SessionBenchmarks.tsx`)**:
   - Classify each persisted `ArenaRun` cleanly via backward-compatible JSONB predicates: a run is **prompted** if either `NULLIF(BTRIM(COALESCE(ar.config_a->>'custom_instructions', '')), '') IS NOT NULL` OR `NULLIF(BTRIM(COALESCE(ar.config_b->>'custom_instructions', '')), '') IS NOT NULL`; older runs with `NULL` or missing `config_a`/`config_b` safely classify as **baseline**.
   - Add optional query param `instructions_filter: Literal["all", "baseline", "prompted"] = "all"` to `GET /api/v1/arena/benchmarks` (applying the filter to overview counts and both leaderboards) and expose `baseline_runs: int = 0` and `prompted_runs: int = 0` on `ArenaBenchmarksResponse`.
   - Render a compact `All | Baseline | With Doc Rules` segmented filter and prompted-run count in `SessionBenchmarks.tsx` so prompted experiments never silently skew baseline model or strategy statistics.

6. **Frontend Editor, Presets, Warning Hint, Run Cards, Langfuse & Eval Export (`frontend/src/**`)**:
   - **LeftPane (`DocumentInstructionsCard.tsx`):** Rendered below `IndexList`, collapsed by default (shows an `Active` pill + character count when non-empty). Expands to a textarea (max 2,000 chars), explicit **Save** and **Clear** buttons, **4 technical starter preset chips** (`Executive Bullets`, `Code-First`, `Glossary / Acronyms`, `Pinout / Spec Table` for extracting hardware pins, register addresses, and parameters into a concise Markdown table), and a brief grounding/citation hint warning that strict formatting overrides (e.g., raw JSON output or suppressing citations) can reduce inline `[n]` citation accuracy on lightweight models.
   - **Arena Controls & Drawer (`ArenaControls.tsx`, `PipelineConfigDrawer.tsx`):** Render a compact `Doc Rules: On/Off` quick chip when the active document has non-empty instructions (toggling both sides together in `model_comparison` and `strategy_comparison`), plus per-side `use_custom_instructions` toggles, collapsible `Prompt A` / `Prompt B` override textareas (max 2,000 chars), and the grounding/citation warning hint inside `PipelineConfigDrawer` for `ablation` mode.
   - **Run Cards, Langfuse & Golden Eval Export (`ArenaRunCard.tsx`, `ExportEvalModal.tsx`, `services/arena.py`):** Show a compact `Doc Rules` badge (`Doc Rules` when shared, `Doc Rules: A only` / `B only` when single-sided, or `Prompt A vs B` when Side A and Side B prompts differ) with per-side hover tooltip preview on `ArenaRunCard`. Log active per-side `custom_instructions` in Langfuse `arena_run`, `generation_a`/`generation_b`, and `llm_judge` inputs, and include shared or per-side `custom_instructions` in Milestone 8's exported Golden Eval JSON.

### Verification Steps & Definition of Done
1. `uv run alembic upgrade head` applies `0003_document_custom_instructions` cleanly.
2. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest -v` -> all pass (covering validation, Demo 403 protection, retrieval isolation, `Prompt A vs. Prompt B` resolution & snapshotted Side Retry, subordinate prompt framing, `instruction_violations` capping, asymmetric/dual-prompt judge grading, Langfuse inputs, and `GET /api/v1/arena/benchmarks` `instructions_filter` backward compatibility on legacy `NULL` configs).
3. `cd frontend && npm run build` -> passes cleanly with 0 errors.
4. Append Milestone 9 entry to `docs/DEV_LOG.md`.

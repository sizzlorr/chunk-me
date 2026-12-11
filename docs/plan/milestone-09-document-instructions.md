← [Master Plan](../PLAN.md) · [Prev: M8](milestone-08-near-miss-eval-export.md) · [Next: M10](milestone-10-vector-map.md)

# Milestone 9: Document-Level Custom Instructions (General Prompt)

### Goal & Scope
Allow users to attach persistent domain rules and formatting constraints to a document (applied to generation and LLM-as-a-Judge compliance grading without altering search queries), with a quick per-run Arena toggle.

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
│   │   └── arena.py                          # Optional custom_instructions on ArenaStreamRequest & metrics/run snapshot
│   ├── api/v1/documents.py                   # PATCH /api/v1/documents/{document_id}/instructions
│   └── services/
│       ├── arena.py                          # Inject Document Instructions block into generation prompt (retrieval untouched)
│       └── evaluator.py                      # Include active custom_instructions in judge prompt
├── frontend/src/
│   ├── api/
│   │   ├── types.ts                          # Update DocumentSummary & ArenaStreamRequest
│   │   └── client.ts                         # updateDocumentInstructions() API call
│   └── components/
│       ├── left-pane/
│       │   ├── LeftPane.tsx
│       │   └── DocumentInstructionsCard.tsx  # Collapsible editor (Postgres for uploads; localStorage for Demo docs)
│       └── center-pane/
│           ├── ArenaControls.tsx             # "Doc Rules: On/Off" toggle chip when instructions exist
│           └── CenterArenaPane.tsx           # Pass active custom_instructions when toggle is enabled
└── tests/unit/
    ├── test_documents.py                     # PATCH instructions validation, session ownership, and Demo 403 protection
    ├── test_arena.py                         # Verify custom_instructions shape prompt while raw query drives retrieval
    └── test_evaluator.py                     # Verify judge prompt evaluates instruction compliance
```

### Core Components & Contracts
1. **Persistence & Demo Isolation (`0003_document_custom_instructions.py`, `api/v1/documents.py`)**:
   - Add nullable `custom_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)` on `Document`.
   - `PATCH /api/v1/documents/{document_id}/instructions` validates `<= 2000` characters, persists trimmed text (or `None` when cleared) for session-owned documents, and rejects `is_demo=True` documents with `HTTP 403 Forbidden`.
   - On read-only Demo documents in the frontend, `DocumentInstructionsCard` stores session-local overrides in `localStorage` keyed by `document_id` with a clear *"Session-only override (Demo doc)"* indicator so users can test instructions anywhere without mutating shared demo records.
2. **Retrieval Isolation & Prompt/Judge Injection (`services/arena.py`, `services/evaluator.py`)**:
   - `HybridRetrievalService.retrieve()` continues receiving only the raw `query` — custom instructions never pollute embeddings or FTS queries.
   - `ArenaStreamRequest` accepts `custom_instructions: str | None = None`; when provided, `build_grounded_rag_prompt()` appends a delimited `Document Instructions` section framed as formatting/domain rules subordinate to factual grounding and `[n]` citation rules, and stores the applied instructions on run metadata so Side Retry preserves them.
   - `_build_single_side_prompt()` in `ArenaEvaluator` includes active `custom_instructions` so existing `answer_relevancy` and `notes` evaluate instruction compliance without expanding the 3-metric schema.
3. **Frontend Toggle (`ArenaControls.tsx`)**:
   - Render a compact `Doc Rules: On/Off` toggle chip whenever the active document has non-empty instructions (defaulting to `On` when instructions exist).

### Verification Steps & Definition of Done
1. `uv run alembic upgrade head` applies `0003_document_custom_instructions` cleanly.
2. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest -v` -> all pass.
3. `cd frontend && npm run build` -> passes cleanly with 0 errors.
4. Append Milestone 9 entry to `docs/DEV_LOG.md`.

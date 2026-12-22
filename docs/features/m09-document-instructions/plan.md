# Implementation Plan: Document-Level Custom Instructions (General Prompt)

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m09-document-instructions`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `db/` & `alembic/` | `src/chunk_me/db/models.py`, `alembic/versions/0008_document_custom_instructions.py` | Nullable `Document.custom_instructions` column & migration |
| `schemas/` | `src/chunk_me/schemas/{documents,arena}.py` | `UpdateInstructionsRequest`, `InstructionsFilter`, `SidePipelineConfig` & `ArenaStreamRequest` fields, benchmark counts |
| `services/arena/` | `instructions.py`, `prompts.py`, `repository.py`, `streaming.py`, `tracing.py`, `service.py`, `__init__.py` | Per-side resolution, subordinate prompt injection, snapshotting, retry replay, Langfuse inputs |
| `services/evaluator/` | `prompts.py`, `evaluator.py` | `instruction_violations` schema, relevancy caps, per-side Prompt A vs B & asymmetric grading |
| `api/v1/` | `src/chunk_me/api/v1/{documents,arena}.py` | `PATCH /documents/{id}/instructions` & `GET /arena/benchmarks?instructions_filter=...` |
| `frontend/src/` | `api/{types,client}.ts`, `utils/{docInstructions,pipelineConfig}.ts`, `left-pane/{DocumentInstructionsCard,LeftPane}.tsx`, `center-pane/{ArenaControls,PipelineConfigDrawer,pipeline-config/*,useArenaConfig,CenterArenaPane,RunConfigModal,ArenaRunCard,ExportEvalModal}.tsx`, `right-pane/SessionBenchmarks.tsx` | Editor, presets, quick toggle, ablation prompt overrides, run-card badge, eval export, benchmark filter |
| `tests/` | `tests/unit/{test_document_instructions,test_arena_instructions,test_evaluator_judge}.py`, `tests/integration/test_arena_benchmarks_db.py` | Unit & Postgres integration test coverage |

## 2. Ordered Implementation Checklist
- [x] **1.** Add `Document.custom_instructions` and Alembic migration `0008_document_custom_instructions.py` (revision ID `0008_doc_custom_instructions` for `VARCHAR(32)`)
- [x] **2.** Update `src/chunk_me/schemas/{documents,arena}.py` with instruction validation, `InstructionsFilter`, and benchmark counts
- [x] **3.** Add `PATCH /api/v1/documents/{document_id}/instructions` and expose `custom_instructions` on `DocumentSummary` (`src/chunk_me/api/v1/documents.py`)
- [x] **4.** Create `src/chunk_me/services/arena/instructions.py` and wire per-side resolution, subordinate prompt framing, snapshotting, Side Retry preservation, and Langfuse inputs across `services/arena/{prompts,repository,streaming,tracing,service,__init__}.py`
- [x] **5.** Update `src/chunk_me/services/evaluator/{prompts,evaluator}.py` with `instruction_violations`, deterministic relevancy caps, and per-side grading
- [x] **6.** Update `src/chunk_me/api/v1/arena.py` with backward-compatible SQL `instructions_filter` and unfiltered `baseline_runs`/`prompted_runs` counts
- [x] **7.** Update `frontend/src/api/{types,client}.ts`, create `frontend/src/utils/docInstructions.ts`, and update `frontend/src/utils/pipelineConfig.ts`
- [x] **8.** Create `frontend/src/components/left-pane/DocumentInstructionsCard.tsx` and wire into `LeftPane.tsx` / `WorkbenchShell.tsx`
- [x] **9.** Update `ArenaControls.tsx`, `PipelineConfigDrawer.tsx`, `pipeline-config/{GenerationSettingsSection,PipelineSettingsPanel,ModeSetupSection}.tsx`, `useArenaConfig.ts`, `CenterArenaPane.tsx`, `RunConfigModal.tsx`, `ArenaRunCard.tsx`, `ExportEvalModal.tsx`, and `SessionBenchmarks.tsx`
- [x] **10.** Add unit and integration tests (`test_document_instructions.py`, `test_arena_instructions.py`, `test_evaluator_judge.py`, `test_arena_benchmarks_db.py`)
- [x] **11.** Run `uv run alembic upgrade head`, audit `<= 600L` line counts, run all `AGENTS.md` quality gates, and commit on `feat/m09-document-instructions`

## 3. Verification Commands
- `uv run alembic upgrade head`
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- `src/chunk_me/services/arena/service.py` is currently at `600L`, `tracing.py` is `574L`, `evaluator.py` is `563L`, and `ArenaRunCard.tsx` is `596L` — keep additions crisp or extract helpers into `services/arena/instructions.py` so modules stay `<= 600` lines.
- `retrieval_key()` in `SidePipelineConfig` MUST exclude `use_custom_instructions` and `custom_instructions` so Prompt A vs B and ON vs OFF ablations deduplicate retrieval.
- Demo docs (`is_demo=True`) must return `HTTP 403` on `PATCH /instructions` and use `localStorage` overrides client-side wrapped in `try/catch`.
- Do not edit `docs/DEV_LOG.md` or `docs/PLAN.md` during `start-issue`.

# Feature Spec: Document-Level Custom Instructions (General Prompt)

- **ID:** `m09`
- **Source:** [docs/plan/milestone-09-document-instructions.md](../../plan/milestone-09-document-instructions.md)
- **Branch:** `feat/m09-document-instructions`
- **Date:** 2026-12-22

## 1. Objective
Allow users to attach persistent domain rules and formatting constraints to a document so generation and LLM-as-a-Judge compliance grading honor them without polluting retrieval embeddings or FTS queries. Provide a quick per-run Arena toggle, per-side `Prompt A vs. Prompt B` overrides in Pipeline Ablation mode, clean baseline benchmark isolation, run-card visibility, Langfuse tracing, and Golden Eval export.

## 2. Scope & Non-Goals
- **In Scope:**
  - Nullable `documents.custom_instructions` TEXT column via Alembic migration `0008_document_custom_instructions.py` (`down_revision = "0007_document_figures"`).
  - `PATCH /api/v1/documents/{document_id}/instructions` (`<= 2000` chars, trimmed, empty -> `None`, session-owned only, `403 Forbidden` on `is_demo=True`).
  - Frontend session-only `localStorage` override + Reset button for `is_demo=True` documents (safe `try/catch`).
  - Per-side `use_custom_instructions: bool = True` and `custom_instructions: str | None = None` on `SidePipelineConfig` (excluded from `retrieval_key()` so retrieval stays deduplicated), plus top-level `custom_instructions: str | None = None` on `ArenaStreamRequest`.
  - Per-side resolution precedence, subordinate system prompt framing, `config_a`/`config_b` snapshotting on `arena_runs`, snapshotted Side Retry, and live Rerun.
  - Evidence-first `instruction_violations: list[str]` in judge schema with deterministic `answer_relevancy` caps (`0.85` for 1, `0.75` for 2+) without modifying `faithfulness`, plus per-side grading for Prompt A vs B and asymmetric ON vs OFF ablations.
  - Backward-compatible SQL `instructions_filter: Literal["all", "baseline", "prompted"] = "all"` plus `baseline_runs` and `prompted_runs` counts on `GET /api/v1/arena/benchmarks`.
  - `DocumentInstructionsCard` (collapsed by default, 4 starter preset chips, grounding warning hint), `ArenaControls` quick `Doc Rules` toggle, `PipelineConfigDrawer` per-side toggle + override textareas, `ArenaRunCard` badge + hover tooltip, `ExportEvalModal` JSON fields, `SessionBenchmarks` filter UI.
- **Out of Scope / Non-Goals:**
  - No migration or schema change on `arena_runs`.
  - No injection of custom instructions into embedding or FTS retrieval queries.
  - Editing `docs/DEV_LOG.md` or `docs/PLAN.md` (deferred to `/ship`).

## 3. Functional Requirements
1. **FR-1 (Persistence & Demo Isolation):** Uploaded docs persist `custom_instructions` in Postgres via `PATCH /api/v1/documents/{document_id}/instructions` (`403` on demo docs, `404` cross-session, `422` if `> 2000` chars). Demo docs store session-local overrides in `localStorage` with a `"Session-only (Demo doc)"` badge and Reset button.
2. **FR-2 (Per-Side Resolution & Snapshotting):**
   - `use_custom_instructions=False` -> `None`.
   - `use_custom_instructions=True` + non-empty side override -> side override.
   - `use_custom_instructions=True` + empty side override -> shared `ArenaStreamRequest.custom_instructions` (or `Document.custom_instructions` if request field omitted).
   - Resolved effective values snapshot onto `arena_runs.config_a` / `config_b`. Side Retry replays the snapshotted prompt; full Rerun reads live doc rules + drawer state.
3. **FR-3 (Retrieval Isolation & Subordinate Framing):** `HybridRetrievalService.retrieve()` receives only the raw `query`; `retrieval_key()` excludes `use_custom_instructions` and `custom_instructions`. `build_grounded_rag_prompt()` appends instructions at the end of `system_prompt` framed strictly subordinate to factual grounding and inline `[n]` citation rules.
4. **FR-4 (Judge Compliance Grading):** `_SingleSideJudgeOutput` captures `instruction_violations: list[str]`. `answer_relevancy` is capped at `0.85` (1 violation) or `0.75` (2+ violations) when `not expect_abstention` without altering `faithfulness`, and violations appear in `notes`. Each side is graded against its own resolved prompt.
5. **FR-5 (Benchmark Isolation):** `GET /api/v1/arena/benchmarks` classifies runs as `prompted` iff `config_a->>'custom_instructions'` or `config_b->>'custom_instructions'` is non-blank; legacy `NULL` configs classify as `baseline`. Supports `instructions_filter` (`all | baseline | prompted`) and returns unfiltered `baseline_runs` and `prompted_runs`.
6. **FR-6 (Frontend UX, Langfuse & Eval Export):** UI surfaces `DocumentInstructionsCard`, `ArenaControls` quick toggle, `PipelineConfigDrawer` per-side controls/overrides, `ArenaRunCard` badge + tooltip, `ExportEvalModal` JSON export fields, and `SessionBenchmarks` segmented filter. Langfuse traces/spans record active per-side `custom_instructions`.

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Documents default to empty `custom_instructions` (`None`); `createCleanBaselineSideConfig()` sets `use_custom_instructions: false`; `instructions_filter` separates baseline vs prompted benchmarks cleanly; `retrieval_key()` ignores instruction fields.
- **Async / Concurrency:** All DB access uses SQLAlchemy 2.0 async `AsyncSession`; Arena retains `asyncio.TaskGroup` per-side error isolation and `asyncio.Semaphore` throttling.
- **Auth & Isolation:** Bearer JWT only; `is_demo=True OR session_id == current_session.session_id` scoping; `403` on demo mutation; `localStorage` wrapped in `try/catch`.
- **Prompt Safety & Observability:** Instructions and context respect `UNTRUSTED_CONTEXT_RULE` / `wrap_untrusted_context()`; Langfuse traces/generations/judge spans include active per-side `custom_instructions` with typed no-op fallback.
- **Stack Guardrails:** Zero new dependencies; no `litellm`, `torch`, `sentence-transformers`, `EventSource`, cookie auth, or `os.environ`.

## 5. API, Schema & Database Contracts
- **Migration:** `alembic/versions/0008_document_custom_instructions.py` (`documents.custom_instructions TEXT NULL`).
- **Endpoints:**
  - `PATCH /api/v1/documents/{document_id}/instructions` (`UpdateInstructionsRequest` -> `DocumentSummary`)
  - `GET /api/v1/arena/benchmarks?document_id=...&instructions_filter=all|baseline|prompted`
- **Schemas:** `schemas/documents.py`, `schemas/arena.py`, `frontend/src/api/types.ts`.

## 6. Edge Cases & Failure Modes
- Blank/whitespace-only instructions normalize to `None` everywhere (DB, Arena requests, SQL benchmark predicate).
- Demo document `PATCH /instructions` returns `403`; frontend stores override safely in `localStorage`.
- Legacy `arena_runs` with `config_a = NULL` / `config_b = NULL` classify cleanly as `baseline`.
- Filtered `SessionBenchmarks` view with 0 matching runs keeps the `All | Baseline | With Doc Rules` segmented control visible so users can switch back.
- Side Retry with `request.config` overriding temperature/max_tokens still preserves that side's snapshotted `custom_instructions`.

## 7. Acceptance Criteria
- [x] Alembic migration `0008_doc_custom_instructions` applies cleanly (`upgrade head`).
- [x] `PATCH /api/v1/documents/{id}/instructions` validation, isolation, and Demo `403` tested in `tests/unit/test_document_instructions.py`.
- [x] Retrieval isolation, per-side precedence, subordinate framing, snapshotting, Side Retry replay, and Langfuse inputs tested in `tests/unit/test_arena_instructions.py`.
- [x] `instruction_violations` capping and Prompt A vs B / asymmetric grading tested in `tests/unit/test_evaluator_judge.py`.
- [x] Benchmark SQL `instructions_filter` and legacy `NULL` backward compatibility tested in `tests/integration/test_arena_benchmarks_db.py`.
- [x] All `AGENTS.md` quality gates (`ruff check`, `ruff format --check`, `mypy`, `pytest`, `frontend npm run build`) pass cleanly.

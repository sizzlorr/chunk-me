# Feature Spec: PDF Figure Extraction RAG Quality Fix & Reliability / UX / CI Hardening

- **ID:** `m26`
- **Source:** [docs/plan/milestone-26-figure-quality-and-hardening.md](../../plan/milestone-26-figure-quality-and-hardening.md)
- **Branch:** `feat/m26-figure-quality-and-hardening`
- **Date:** 2027-01-02

## 1. Objective
Fix the confirmed Milestone 15 PDF figure-extraction RAG regressions (uncaptioned shaded source-code/callout vector boxes displacing relevant tables, and reused duplicate artwork losing distinct page/caption entries) while decomposing `figure_extractor.py` below 600 lines and resolving the P1 reliability, frontend UX, test-double, and CI hardening bundle surfaced in the `DEV_LOG.md` audit.

## 2. Scope & Non-Goals
- **In Scope:**
  - **Track A (`M15` Follow-Up):**
    - Extract caption geometry and stitching helpers from `src/chunk_me/services/figure_extractor.py` into `src/chunk_me/services/figure_captions.py`.
    - Reject uncaptioned `vector` drawing clusters that are plain background/border fills or exceed extracted-text density thresholds inside their bounding box.
    - Preserve distinct `DocumentFigure` entries when identical artwork (`image_sha256`) is reused across distinct captions/pages while continuing to suppress repeating margin logos (`> 2` pages) and uncaptioned duplicates.
    - Reuse cached `vision_description` by `image_sha256` across sibling `DocumentFigure` rows within the same **Document** (including when Redis is cold or disabled) at `$0` extra Vision cost.
  - **Track B (Reliability, UX & CI Hardening):**
    - Require `done_received` in `SseRunAccumulator.to_arena_run_read()` and retry premature clean SSE EOF in `RagBenchClient.stream_arena_run()`.
    - Ensure `trace.end()` runs on `asyncio.CancelledError` during pre-coordinator retrieval in `ArenaService.stream_run()`.
    - Guard `decodeURIComponent` in `frontend/src/App.tsx` against malformed `/results/%ZZ` paths, and guard `handleConfirmDeleteReport` / `handleQuickPublishReport` in `useResultsReportLoader.ts` against stale/unmounted updates.
    - Fix `390x844` filename overflow in `ReportHeaderActions.tsx`, portal-mount `SaveBenchmarkReportModal.tsx`, distinguish active shared custom instructions from `Clean Baseline` in `ArenaControls.tsx` / `pipelineConfig.ts`, and gate `"Custom instructions"` in `RunConfigModal.tsx` on `use_custom_instructions ?? true`.
    - Align `SpyObservability.start_trace()` to return a no-op `TraceHandle(None, None)` when `enabled=False`.
    - Add `npm run lint:boundaries` and Alembic `upgrade head` -> `downgrade base` -> `upgrade head` round-trip verification to `.github/workflows/ci.yml`.
- **Out of Scope / Non-Goals:**
  - Zero Alembic migrations, zero DB schema changes, and zero changes to canonical **Config Hash** semantics or default **Baseline** parameters.
  - No Vitest/Playwright CI suite setup (Milestone 21) and no client-side **Chunk** highlighting (Milestone 12).
  - No new demo PDFs, cross-**Document** Vision caption reuse, or Vision timeout-budget redesign.
  - No breaking changes to existing `/api/v1/*` request/response contracts or `experiments/` schemas.

## 3. Functional Requirements
1. **FR-1 (`figure_captions.py` Split):** Caption regexes, placement constants, and helper functions (`join_caption_parts`, `matches_caption_column`, `stitch_caption_lines`, `find_nearby_caption`) live in `src/chunk_me/services/figure_captions.py` with zero circular imports; `figure_extractor.py` remains `< 600` lines.
2. **FR-2 (Uncaptioned Text-Box Vector Rejection):** Uncaptioned (`nearby_caption is None`) `vector` candidates are rejected when overlapping text reaches `weighted_chars >= 280`, OR (`text_area_ratio >= 0.25 and weighted_chars >= 120`), OR (`line_count >= 6 and weighted_chars >= 100 and is_simple_background_box`). Captioned figures and sparse/zero-text vector boxes are never rejected by this filter.
3. **FR-3 (Caption-Aware Artwork Deduplication):** Repeating hashes appearing on `> 2` pages remain dropped. Within `<= 2` pages sharing an `image_sha256`: if any occurrence is captioned, keep one occurrence (largest area / earliest page) per distinct normalized caption and drop uncaptioned duplicates; if none are captioned, keep one occurrence (largest area / earliest page).
4. **FR-4 (In-Document Vision Caption Reuse):** `VisionCaptioner.caption_document_figures()` seeds known descriptions from any figure with non-empty `existing_description`, calls `caption_figure()` at most once per unique uncached `image_sha256`, and fans out the resolved `(description, model)` to sibling rows via `_persist_safely` at `$0` extra Vision cost (even with `redis_client=None`). `IndexingService._build_figure_drafts()` delegates to this batch helper and also propagates `existing_description` across siblings when no captioner is configured.
5. **FR-5 (SSE Truncation Guard):** `SseRunAccumulator` tracks `done_received: bool` (set on `event: done` even if `data` is empty). `to_arena_run_read()` raises `BenchClientError` if `not done_received`. `RagBenchClient.stream_arena_run()` retries premature clean EOF up to `max_retries` with backoff before raising `BenchClientError`.
6. **FR-6 (Arena Retrieval Cancellation Trace Cleanup):** `ArenaService.stream_run()` guarantees `trace.end()` runs once on `asyncio.CancelledError` (or any `BaseException`) raised between `start_trace()` and handing ownership to `_coordinate()`, without double-ending when retrieval `except Exception` already closes the trace.
7. **FR-7 (Frontend Route & Async Lifecycle Safety):** `App.tsx` safely decodes `/results/<segment>` via `try/catch` returning the raw segment on `URIError`. `useResultsReportLoader.ts` tracks mounted state and guards `handleConfirmDeleteReport` / `handleQuickPublishReport` state updates and callbacks against unmounted or superseded requests.
8. **FR-8 (Frontend Layout, Modal & Pill Polish):** `ReportHeaderActions.tsx` applies `items-start sm:items-center` on the title/icon row and `[overflow-wrap:anywhere]` on metadata `<p>` (without redundant `break-words`, which overrides `anywhere` in Tailwind v4). `SaveBenchmarkReportModal.tsx` renders via `createPortal(..., document.body)`. `pipelineConfig.ts` reports `"Custom Prompt"` when shared non-empty custom instructions are active (`use_custom_instructions` enabled), and `ArenaControls.tsx` displays `· Customized` rather than `· Defaults` when `!isDefaults`. `RunConfigModal.tsx` displays `"Disabled"` for `"Custom instructions"` when `use_custom_instructions` is `false`.
9. **FR-9 (Test Double & CI Guardrails):** `SpyObservability(enabled=False).start_trace()` returns `TraceHandle(None, None)` without appending to `self.traces`. `.github/workflows/ci.yml` runs `alembic upgrade head && alembic downgrade base && alembic upgrade head` in `backend` and `npm run lint:boundaries` in `frontend`.

## 4. Invariants & Contracts Reference
- Follow [AGENTS.md](../../../AGENTS.md), `.agents/rules/`, and [docs/OUT_OF_SCOPE.md](../../OUT_OF_SCOPE.md) (do not duplicate global rules here).
- **Baseline-First & Opt-In Configurability:** `include_figures` stays opt-in (`false` by default); default **Baseline** indexing, retrieval, and `compute_config_hash()` behavior are unchanged.
- **Feature-Specific Constraints:** Zero Alembic schema migrations; `document_figures` already permits duplicate `image_sha256` per `(document_id, figure_id)`. All modified Python modules under `src/chunk_me/` stay strictly `< 600` lines (except pre-existing `bench/client.py`, which should be kept clean/minimal).

## 5. API, Schema & Database Contracts
- **Backend Schemas (`src/chunk_me/schemas/`):** No changes.
- **API Endpoints (`src/chunk_me/api/v1/`):** No changes.
- **Database / Alembic (`src/chunk_me/db/`, `alembic/versions/`):** No schema or migration changes; CI now verifies full `upgrade head` -> `downgrade base` -> `upgrade head` round-trip.
- **Frontend Types & UI (`frontend/src/api/types.ts`, `frontend/src/`):** No `types.ts` changes; UI-only fixes across 6 existing files plus `pipelineConfig.ts`.

## 6. Edge Cases & Failure Modes
- **Vector diagram with sparse labels or zero text:** Must NOT be rejected by FR-2.
- **Captioned code-like figure:** Must NOT be rejected by FR-2 because `nearby_caption` is present.
- **Two identical raster images with 1 captioned + 1 uncaptioned copy:** Collapses to the single captioned copy (preserving prior deduplication contract).
- **Two identical raster images with 2 distinct captions (e.g., `Fig. 3` vs `Fig. 4`):** Both retained as distinct `DocumentFigure` drafts; Vision LLM called once and shared at `$0` extra cost.
- **Repeated margin logo on 3+ pages (even if near a caption):** Still dropped by `len(hash_pages[digest]) > _MAX_REPEAT_PAGES`.
- **Sibling figure persist error during Vision fan-out:** Logged safely via `_persist_safely`; never fails the leader or other siblings.
- **Clean SSE EOF with `event: done` and empty payload (`data: `):** Counts as `done_received = True` only if `event: done` arrived; missing `event: done` triggers retry.
- **Malformed URL `/results/%ZZ`:** Renders report error state without crashing React with `URIError`.

## 7. Acceptance Criteria
- [x] All FR-1 through FR-9 implemented cleanly with zero regressions.
- [x] `figure_extractor.py`, `figure_captions.py`, `indexing.py`, and `arena/service.py` are each `< 600` lines.
- [x] New unit & integration tests cover FR-1–FR-6 and FR-9 at the agreed public seams.
- [x] `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, and `cd frontend && npm run lint:boundaries && npm run build` all pass cleanly.

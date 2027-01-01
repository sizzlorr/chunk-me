← [Master Plan](../PLAN.md) · [Prev: M25](milestone-25-test-suite-optimization.md)

# Milestone 26: PDF Figure Extraction RAG Quality Fix & Reliability / UX / CI Hardening

### Goal & Scope

Deliver a targeted, zero-migration P1 hardening milestone combining the confirmed Milestone 15 figure-extraction RAG regression fixes with the small reliability, frontend UX, and CI bugfix bundle surfaced in the `DEV_LOG.md` audit:

#### Track A — PDF Figure Extraction RAG Quality Fix & Modularity (`M15` Follow-Up)
1. **Filter Uncaptioned Source-Code & Callout Vector Boxes:** In `src/chunk_me/services/figure_extractor.py`, reject uncaptioned `vector` candidates returned by `page.cluster_drawings()` that are plain background fills or exceed a high extracted-text density threshold inside their bounding box. Fixes the confirmed regression in `experiments/2026-12-24-include-figures-v2-captions` where uncaptioned code box `FIG-43-1` ranked `#2` under FlashRank and displaced `Table 3` SPI0 data into **Near-Miss Chunks**.
2. **Preserve Distinct Page & Caption Links for Reused Duplicate Artwork:** Update cross-page deduplication in `extract_pdf_figures()` so identical artwork (`image_sha256`) reused across distinct pages/captions (e.g., `Fig. 3` vs. `Fig. 4`, `Fig. 9` vs. `Fig. 10`) retains separate `DocumentFigure` rows (no schema change needed because `document_figures` is uniquely constrained on `(document_id, figure_id)`, not `image_sha256`), while continuing to skip repeating margin logos/headers (`>= 3` pages or identical uncaptioned duplicates) and reusing cached `vision_description` by `image_sha256` across rows in the same **Document** (including when Redis is cold/disabled) at `$0` extra Vision cost.
3. **Decompose `figure_extractor.py` Below 600 Lines:** Extract caption geometry and stitching helpers (`_join_caption_parts`, `_matches_caption_column`, `_stitch_caption_lines`, `_find_nearby_caption`) into a sibling module `src/chunk_me/services/figure_captions.py` so `figure_extractor.py` drops cleanly below the 600-line ceiling.

#### Track B — Reliability, Frontend UX & CI Hardening Bundle (Zero Schema Migrations)
1. **CLI Bench SSE Truncation Guard (`M19`):** Require `done_received` in `_SseRunAccumulator.to_arena_run_read()` (`src/chunk_me/bench/sse.py`) so a premature clean proxy EOF triggers retry instead of checkpointing a truncated **Arena Run**.
2. **Arena Retrieval Cancellation Trace Cleanup (`M20`):** Ensure `trace.end()` runs on `asyncio.CancelledError` during retrieval in `src/chunk_me/services/arena/service.py`.
3. **Frontend URL & Request-Race Safety (`M18`):** Guard `decodeURIComponent` in `frontend/src/App.tsx` against malformed `/results/%ZZ` paths, and add request-sequence cancellation plus safe `finally` guards in `frontend/src/components/results/useResultsReportLoader.ts`.
4. **Mobile Overflow & Modal / Pill Polish (`M20`, `M23`, `M9`):**
   - Add `break-words [overflow-wrap:anywhere]` on `document_filename` and `items-start sm:items-center` on the title/icon row in `frontend/src/components/results/ReportHeaderActions.tsx` (eliminates `+17px` horizontal overflow at `390x844`).
   - Portal-mount `frontend/src/components/center-pane/SaveBenchmarkReportModal.tsx` via `createPortal(..., document.body)` matching `ExportEvalModal`.
   - Distinguish active shared custom instructions from the `Clean Baseline` pill in `frontend/src/components/center-pane/ArenaControls.tsx`.
   - Gate the `"Custom instructions"` row in `frontend/src/components/center-pane/RunConfigModal.tsx` on `use_custom_instructions ?? true`.
5. **Test Double & CI Guardrail Alignment (`M25`, `M8A`):**
   - Align `SpyObservability.start_trace()` in `tests/conftest.py` to return a no-op `TraceHandle(None, None)` when `enabled=False`.
   - Add `npm run lint:boundaries` to the `frontend` job in `.github/workflows/ci.yml` and add an automated Alembic `upgrade head` -> `downgrade base` -> `upgrade head` round-trip check (in CI or `tests/integration/`).

#### Explicit Non-Goals
- Zero Alembic migrations, zero DB schema changes, and zero changes to canonical **Config Hash** semantics or default **Baseline** parameters.
- No Vitest/Playwright CI suite setup (tracked in [Milestone 21](milestone-21-frontend-tests-proxy-observability.md)) and no client-side **Chunk** highlighting (tracked in [Milestone 12](milestone-12-chunk-highlighting.md)).
- No seeding of new demo PDFs, cross-**Document** Vision caption reuse, or Vision timeout-budget redesign (deferred to a separate follow-up).
- No breaking changes to existing `/api/v1/*` request/response contracts or `experiments/` file schemas.

---

### Guardrails & Invariants
- **Baseline-First Preserved:** `include_figures` remains opt-in (`false` by default); default **Baseline** indexing and retrieval pipelines are untouched, and `compute_config_hash()` remains backwards-compatible.
- **Engineering & Layer Boundaries:** Follow [AGENTS.md](../../AGENTS.md), canonical [GLOSSARY.md](../../GLOSSARY.md) vocabulary, and scoped rules under `.agents/rules/` (`ai-rag-security.md`, `backend-db-infra.md`, `frontend.md`): `mypy --strict`, `ruff`, AST layer boundaries, `npm run lint:boundaries`, no `# noqa` / `@pytest.mark.skip`, and keep modified Python modules `< 600` lines.
- **Zero Rejected Scope:** Introduces nothing from [OUT_OF_SCOPE.md](../OUT_OF_SCOPE.md) (no feature flags, no external object storage, no heavy ML dependencies).

---

### Test Seams
- **Figure Extraction Seam (`extract_pdf_figures` in `src/chunk_me/services/figure_extractor.py` via `tests/unit/test_figure_extractor.py`):**
  - *Catches:* Uncaptioned code-block/callout vector box rejection, preservation of captioned vector diagrams, retention of reused duplicate artwork with distinct pages/captions, suppression of repeating 3+-page margin logos, and parity after splitting `figure_captions.py`.
  - *Misses:* Real PyMuPDF rendering quirks on unseen external PDFs (mitigated by testing on synthetic PyMuPDF pages with shaded rects + dense text blocks and reused XObject images).
  - *External-only mocks:* None (pure local `pymupdf` in-memory PDFs).
- **In-Document Vision Caption Reuse Seam (`IndexingService` / `VisionCaptioner` via `tests/unit/test_vision_captioner.py` & `tests/integration/test_figures_db.py`):**
  - *Catches:* A second `DocumentFigure` sharing an `image_sha256` within the same **Document** reuses `vision_description` at `$0` extra Vision call even when Redis is cold/disabled.
  - *Misses:* Live Gemini/OpenRouter vision provider latency (external `LLMProvider` mocked at protocol boundary).
- **Bench SSE & Arena Service Seams (`parse_sse_stream` / `_SseRunAccumulator` in `src/chunk_me/bench/sse.py` and `ArenaService` in `src/chunk_me/services/arena/service.py` via `tests/unit/test_bench_sse.py` & `tests/unit/test_arena_tracing_spans.py`):**
  - *Catches:* Premature clean SSE EOF raising a retryable error instead of returning a partial `ArenaRunRead`; `trace.end()` invoked when retrieval raises `asyncio.CancelledError`; `SpyObservability(enabled=False)` returning a no-op `TraceHandle`.
  - *External-only mocks:* Mock HTTP/SSE byte stream and fake LLM/observability boundaries only.
- **Alembic Round-Trip Seam (Postgres integration / CI step):**
  - *Catches:* Broken `downgrade()` functions or index/column cleanup regressions across migrations `0001`–`0009`.
  - *Misses:* Data-migration behavior on multi-GB production tables.
- **Frontend Verification Seam (`npm run lint:boundaries && npm run build` + Playwright smoke checks during `/review` / `/ship`):**
  - *Catches:* Type errors, import boundary violations, malformed `/results/%ZZ` crash handling, `390x844` header overflow on long underscore filenames, `SaveBenchmarkReportModal` portal stacking, `Clean Baseline` vs. shared instructions pill state, and `RunConfigModal` instruction gating.
  - *Misses:* Permanent CI browser regression coverage until [Milestone 21](milestone-21-frontend-tests-proxy-observability.md) lands.

---

### Merge Danger
- **Door:** `two-way` — pure logic, UI, test, and CI refinements; zero DB migrations, zero **Config Hash** changes, zero breaking API changes; fully reversible via `git revert`.
- **Blast Radius:** Medium-low — touches PDF upload figure extraction (`figure_extractor.py` + new `figure_captions.py`), in-**Document** Vision caption reuse, CLI bench SSE parsing, Arena cancellation tracing, 6 frontend files (`App.tsx`, `useResultsReportLoader.ts`, `ReportHeaderActions.tsx`, `SaveBenchmarkReportModal.tsx`, `ArenaControls.tsx`, `RunConfigModal.tsx`), `tests/conftest.py`, and `.github/workflows/ci.yml`. Newly uploaded figure-bearing PDFs will produce cleaner `document_figures` rows; existing persisted DB rows remain unaffected unless re-uploaded.

---

### Affected Modules & Responsibilities

| Area | Module(s) | Responsibility |
| :--- | :--- | :--- |
| **Figure Extraction** | `src/chunk_me/services/figure_extractor.py`, `src/chunk_me/services/figure_captions.py` *(new)* | Filter uncaptioned high-text-density / plain-fill vector boxes; preserve distinct page/caption entries for reused artwork; extract caption stitching helpers so `figure_extractor.py` stays `< 600` lines. |
| **Vision Caption Reuse** | `src/chunk_me/services/vision_captioner.py` *(and caller in `indexing.py` if needed)* | Reuse cached `vision_description` by `image_sha256` across duplicate `DocumentFigure` rows within the same **Document** even when Redis is cold/disabled. |
| **CLI Bench & Arena** | `src/chunk_me/bench/sse.py`, `src/chunk_me/services/arena/service.py` | Require `done_received` before finalizing streamed **Arena Run** snapshots; close active trace cleanly on `asyncio.CancelledError` during retrieval. |
| **Frontend Fixes** | `frontend/src/App.tsx`, `frontend/src/components/results/useResultsReportLoader.ts`, `frontend/src/components/results/ReportHeaderActions.tsx`, `frontend/src/components/center-pane/SaveBenchmarkReportModal.tsx`, `frontend/src/components/center-pane/ArenaControls.tsx`, `frontend/src/components/center-pane/RunConfigModal.tsx` | Malformed slug decoding guard, request-sequence cancellation + safe `finally` guards, `390x844` filename wrapping, portal modal mount, `Clean Baseline` vs. shared instructions pill clarity, and `use_custom_instructions` row gating. |
| **Tests & CI** | `tests/conftest.py`, `tests/unit/test_figure_extractor.py`, `tests/unit/test_vision_captioner.py`, `tests/unit/test_bench_sse.py`, `tests/unit/test_arena_tracing_spans.py`, `tests/integration/test_figures_db.py`, `.github/workflows/ci.yml` | Align `SpyObservability(enabled=False)` to no-op `TraceHandle`, cover Track A/B seams, run `npm run lint:boundaries` in CI, and verify Alembic `upgrade head` -> `downgrade base` -> `upgrade head`. |

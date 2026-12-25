# Feature Spec: NotebookLM / Gemini-Inspired Compact UI Redesign

- **ID:** `m23`
- **Source:** [docs/plan/milestone-23-notebooklm-ui-redesign.md](../../plan/milestone-23-notebooklm-ui-redesign.md)
- **Branch:** `feat/m23-notebooklm-ui-redesign`
- **Date:** 2026-12-25

## 1. Objective
Transform **ChunkMe** from a dense, border-heavy dark slate interface into a calm, compact, highly readable **NotebookLM / Gemini-inspired** workbench supporting both **Charcoal Dark** and **Paper Light** themes, while preserving 100% of RAG inspection, comparison, benchmarking, and Baseline-First configuration capabilities.

## 2. Scope & Non-Goals
- **In Scope:**
  - Dual-theme CSS custom property system (`Charcoal Dark` + `Paper Light` + OS `prefers-color-scheme` default) persisted in `localStorage` via `chunkme_theme` and CSP-safe `initTheme()` in `frontend/src/main.tsx`.
  - Dedicated `.chunkme-prose` typography stylesheet and compact NotebookLM-style inline citation chips (replacing non-functional `prose prose-invert prose-sm` classes).
  - Full-app redesign across `Header`, `WorkbenchShell` (floating `rounded-[20px]` panes with `8px` gutters on desktop), `LeftPane` + presets, `CenterArenaPane` (single-row ~44px `ArenaControls` bar + floating `rounded-3xl` composer + flattened run cards/stream columns), `RightTelemetryPane` (single active tab accent, `LatencyBreakdown` collapsed by default with 1-line summary, dual-theme `VectorScatterPlot`), `LoginGate`, and `/results` report pages + all 7 SVG charts.
  - Shared UI primitives (`SectionModal`, `SidepanelSectionButton`, `ThemeToggle`, `Tooltip`, `ConfirmModal`, `CopyButton`) and `safeMarkdown` helpers migrated to semantic tokens.
  - Sync `.agents/skills/review/references/ui-ux-rubric.md` with the dual-theme NotebookLM design system and dual-theme Playwright verification.
- **Out of Scope / Non-Goals:**
  - Zero backend API, FastAPI middleware, or Pydantic schema changes.
  - Zero database schema or Alembic migration changes.
  - Zero new npm or Python dependencies (no `@tailwindcss/typography`, no third-party theme library).
  - Zero changes to `frontend/src/api/types.ts` or SSE streaming logic.
  - No `docs/DEV_LOG.md` or `docs/PLAN.md` edits during `start-issue` (deferred to `ship`).

## 3. Functional Requirements
1. **FR-1 (Dual Theme & CSP Safety):** Support `ThemeMode = "system" | "light" | "dark"` with system preference default via `@media (prefers-color-scheme: ...)` in `frontend/src/index.css` and synchronous `initTheme()` in `frontend/src/main.tsx` (zero inline `<script>` in `frontend/index.html`, honoring `script-src 'self'`). Guard all `localStorage` and `matchMedia` calls in `try/catch`. Sync `<meta name="theme-color">`.
2. **FR-2 (Floating Shell & Slim Header):** Slim borderless `48px` `Header` directly on `--bg-canvas` with `ThemeToggle` and quiet ghost actions. Floating `rounded-[20px]` panes on `lg+` with `8px` gutters applied only when adjacent panes are open (no phantom gap on collapsed panes).
3. **FR-3 (Baseline-First Progressive Disclosure):** `StrategyForm` / `PreprocessingFields` wrap optional opt-in enhancements (`contextual_prefix`, `strip_headers_footers`, `normalize_dot_leaders`, `table_format="key_value"`, `include_figures`) behind a collapsible `"Optional Enhancements (off in baseline)"` disclosure that displays an active count badge and auto-expands whenever any non-baseline option is active. `ArenaControls` and `PipelineConfigDrawer` retain clear `Clean Baseline` / `Customized` affordances.
4. **FR-4 (Compact Arena & Readable Prose):** Let the center Arena float directly on `--bg-canvas` with zero outer pane border or bottom divider under `ArenaControls`. Collapse `ArenaControls` into a single ~44px bar with crisp bordered pill controls (`Config` setup summary pill opening `PipelineConfigDrawer`, `Doc Rules`, `Batch`, and `Clear`). Unify horizontal padding (`px-4 lg:px-6`). Upgrade composer to a centered (`max-w-4xl`) floating `rounded-3xl` pill (`--bg-pane` with `--border-strong`). Render Markdown answers and report conclusions/expanded answers with `.chunkme-prose` and compact NotebookLM citation footnote chips. Remove `border-l-[3px]` verdict stripes and concentric borders.
5. **FR-5 (Telemetry Defaults & Dual-Theme Vector Map):** Unify active tab styling across `RightTelemetryPane` tabs using `--accent-soft` + `--accent-primary`. Render `Judge Verdict` and `Retrieved Chunks` as arrowless popup buttons opening `SectionModal` (with `Retrieved Chunks` displaying citations in a 2-column grid inside `max-w-5xl`), and keep `Latency Waterfall` as an inline collapsible spoiler defaulting collapsed with a 1-line summary. Migrate `VectorScatterPlot` and all 7 `/results` SVG charts to semantic CSS variables.
6. **FR-6 (Rubric Sync):** Update `.agents/skills/review/references/ui-ux-rubric.md` for the dual-theme NotebookLM design system, popup-button vs. spoiler sidepanel distinction, and dual-theme Playwright inspection procedure.
7. **FR-7 (Sidepanel Section Buttons, Inline Spoilers & Popups):** Use distinct affordances across both sidepanels — arrowless tactile `SidepanelSectionButton` triggers (no chevron arrow) for popup modals (`SectionModal` at `z-[45]`, below nested `ConfirmModal`/`ManagePresetsModal`/`FigurePreview` at `z-50` and `Tooltip` at `z-[9999]`, with topmost-dialog `Escape` handling) vs. chevron-equipped inline spoilers:
   - **LeftPane:** Popup buttons for `Documents` (badge: doc count + warning dot if awaiting approval; popup includes `+ Upload` header action and open `Session uploads` / `Demo` lists), `Human-in-the-loop approval` (shown when `profiler_thread_id` is set, warning tone), `Indexed strategies` (live indexing/ready/failed badge powered by polling lifted into `LeftPane.tsx`), and `Document instructions` (live `Active`/`Off` badge + preview). Inline spoiler for `Document structure` (`ProfilerCard`, with chevron arrow and compact summary when collapsed).
   - **RightTelemetryPane Inspector:** Popup buttons for `Judge Verdict` (live judging/winner badge + summary) and `Retrieved Chunks` (count + near-miss badge; `max-w-5xl` popup with responsive 2-column citation grid; clicking an inline `[n]` citation auto-switches to `Inspector` and opens this popup scrolled to `[n]`). Inline spoiler for `Latency Waterfall` (`LatencyBreakdown`, collapsed by default with chevron arrow and 1-line `font-mono tabular-nums` summary).

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Zero changes to canonical `config_hash`, backend defaults, or opt-in flags. Every enhancement remains explicitly toggleable and visibly labeled when active; auto-expansion ensures active non-baseline overrides are never hidden.
- **Async / Concurrency:** Frontend-only UI refactor; existing native `fetch()` + `ReadableStream` SSE with `AbortController` stays intact.
- **Auth & Isolation:** Bearer JWT auth, iframe-safe headers, and zero cookie reliance remain intact; all `localStorage` / `matchMedia` accesses guarded with `try/catch`.
- **Observability:** No changes to Langfuse trace helpers or backend observability.
- **Stack Guardrails:** Zero new npm or Python dependencies; strict TypeScript (`tsc -b`), `ruff`, `mypy --strict`, and `pytest` pass cleanly; no `EventSource`, `os.environ`, or inline `<script>`.

## 5. API, Schema & Database Contracts
- **Backend Schemas (`src/chunk_me/schemas/`):** None (unchanged).
- **API Endpoints (`src/chunk_me/api/v1/`):** None (unchanged).
- **Database / Alembic (`src/chunk_me/db/`, `alembic/versions/`):** None (unchanged).
- **Frontend Types (`frontend/src/api/types.ts`):** Unchanged.
- **Frontend Theme Module (`frontend/src/utils/theme.ts`):** Exports `ThemeMode`, `ResolvedTheme`, `THEME_STORAGE_KEY`, `initTheme()`, `getThemeMode()`, `setThemeMode()`, and `useTheme()`.

## 6. Edge Cases & Failure Modes
- **CSP Inline Script Blocking:** Adding an inline `<script>` in `index.html` would violate `script-src 'self'`; avoided via CSS `@media (prefers-color-scheme: ...)` + `initTheme()` in `main.tsx`.
- **Sandboxed Iframe Storage Throws:** `localStorage` / `matchMedia` wrapped in `try/catch` so HF Spaces / restricted iframes fall back gracefully without crashing.
- **Collapsed Pane Phantom Gutter:** Conditional `lg:mr-2` / `lg:ml-2` on open side wrappers avoids an unwanted `8px` gap when collapsed.
- **SVG Hardcoded Dark Colors:** Migrating `VectorScatterPlot` and all 7 `/results` charts + `chartHelpers.ts` to CSS custom properties ensures crisp legibility in both themes.
- **No Unintended Dark Patches in Light Theme:** Final `rg` audit verifies zero leftover `bg-slate-950`, `bg-slate-900`, `border-slate-800`, `text-slate-100`, or `prose-invert` classes in `frontend/src/`.

## 7. Acceptance Criteria
- [ ] Charcoal Dark and Paper Light themes toggle smoothly via `ThemeToggle`, default to OS preference, persist safely in `localStorage`, and work with zero inline `<script>` tags.
- [ ] Floating `rounded-[20px]` panes render with `8px` gutters on `lg+` and collapse cleanly without phantom gaps or horizontal overflow.
- [ ] `ArenaControls` is a single compact bar (~44px) opening `PipelineConfigDrawer`; `StrategyForm` enhancements collapse cleanly and auto-expand when active.
- [ ] `LeftPane` popup buttons (`Documents`, `HITL`, `Indexed strategies`, `Document instructions`) and `RightTelemetryPane` popup buttons (`Judge Verdict`, `Retrieved Chunks`) render as arrowless tactile buttons opening `SectionModal` popups (with `Retrieved Chunks` in a 2-column grid, citation clicks auto-opening the popup, background index polling lifted into `LeftPane.tsx`, and topmost-dialog `Escape` handling); `Document structure` and `Latency Waterfall` render as inline collapsible spoilers with chevron arrows.
- [ ] All Markdown answer columns and `/results` prose render via `.chunkme-prose`; zero `prose-invert` or hardcoded dark slate classes remain in `frontend/src/`.
- [ ] `VectorScatterPlot` and all 7 `/results` SVG charts consume semantic CSS variables for dual-theme legibility.
- [ ] `.agents/skills/review/references/ui-ux-rubric.md` reflects the new dual-theme NotebookLM design system.
- [ ] All quality gates (`ruff check`, `ruff format --check`, `mypy`, `pytest`, `npm run build`) exit `0`.

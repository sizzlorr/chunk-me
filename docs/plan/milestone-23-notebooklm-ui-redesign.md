← [Master Plan](../PLAN.md) · [Prev: M22](milestone-22-agent-governance-metrics.md)

# Milestone 23: NotebookLM / Gemini-Inspired Compact UI Redesign

### Goal & Scope
Transform **ChunkMe** from a dense, border-heavy dark slate interface into a calm, compact, highly readable **NotebookLM / Gemini-inspired** workbench while keeping 100% of RAG inspection, comparison, benchmarking, and Baseline-First configuration capabilities intact.

A read-only UI/UX Architecture audit across `frontend/src/` surfaced 6 concrete root causes of visual overwhelm and poor readability:
1. **Nested Border Soup (3–5 Concentric Boxes Per Region):** `ArenaBatchGroupCard` -> `ArenaRunCard` -> `StreamColumn` -> citation pills/drawer, `EvalVerdictCard` -> `ScoreMetricRow` -> delta badges, and `ProfilerCard` -> stat tiles + recommendation + risk boxes create dozens of competing rectangular frames.
2. **Neon Accent Clash:** Cold `bg-slate-950` mixes 5–6 saturated accents (`cyan`, `indigo`, `amber`, `emerald`, `rose`, `violet`) across passive chrome (e.g., 4 distinct neon icon colors in one `StreamColumn` footer, mismatched active tab colors in `RightTelemetryPane`).
3. **Pill, Badge & Uppercase Micro-Label Proliferation:** Routine metadata is wrapped in bordered pills and almost every heading uses `text-xs font-semibold uppercase tracking-wider`, flattening visual hierarchy.
4. **Broken Markdown Typography & Monospace Overload:** `@tailwindcss/typography` is not installed in `frontend/package.json`, making `prose prose-invert prose-sm` in `StreamColumn.tsx` and `TrialInspectorTable.tsx` no-ops; meanwhile `font-mono text-[10px/11px]` is overused for prose metadata (timestamps, mode labels, config summaries).
5. **Heavy Fixed Chrome Ratio (~38% on `1024×768`):** `Header` (48px), the 3-row `ArenaControls` bar (~105–135px), `SuggestedQuestionsBar`, and the composer (~115px) eat vertical reading space before answer prose appears; `CenterArenaPane` also uses three mismatched horizontal paddings across header, feed, and composer. `RightTelemetryPane` opens both `EvalVerdictCard` and `LatencyBreakdown` by default, pushing `ChunksInspector` below the fold.
6. **High-Density Configuration & Report Surfaces:** `StrategyForm` + `PreprocessingFields` expose all opt-in toggles simultaneously inside a narrow left pane, and `/results` renders headers, KPI cards, 7 charts, and 9-column tables with identical visual weight.

#### Locked-In Design Decisions (Confirmed)
1. **Charcoal Dark Theme (Single Theme):** Ship a calm, NotebookLM-inspired **Charcoal Dark** theme (`#131314` / `#1E1F20`) via a single `:root` CSS custom property block in `frontend/src/index.css` (Paper Light and `ThemeToggle` removed per user refinement).
2. **Full-App Scope:** Redesign the entire frontend — 3-pane Workbench (`WorkbenchShell`, `Header`, `LeftPane`, `CenterArenaPane`, `RightTelemetryPane`, `presets`), `LoginGate`, and `/results` benchmark report pages & SVG charts — plus sync `.agents/skills/review/references/ui-ux-rubric.md`.
3. **Floating Rounded Sidepanels & Open Arena Canvas:** Adopt NotebookLM-style floating `rounded-[20px]` sidepanels (`Left`, `Right`) on a subtle canvas with compact `8px` gutters on desktop (`lg+`), collapsing cleanly into slide-over sheets on narrow/mobile viewports; let the center **Arena** fly directly on `--bg-canvas` without outer pane boundaries, while keeping `Config`, `Doc Rules`, `Batch`, and `Clear` controls as crisp bordered pills.
4. **Compact Arena & Telemetry Defaults:** Collapse `ArenaControls` from 3 stacked rows into a single clickable setup summary bar (~44px) that opens `PipelineConfigDrawer`.
5. **Sidepanel Spoiler-to-Button Popup Model:** Hide `Documents` and `Indexed strategies` alongside `Human-in-the-loop approval`, `Document instructions`, `Judge Verdict`, and `Retrieved Chunks` as compact arrowless **Buttons** (`SidepanelSectionButton`) opening elevated centered **Popup Modals** (`SectionModal`); keep `Document structure` (`ProfilerCard`) and `Latency Waterfall` (`LatencyBreakdown`) as inline collapsible **spoilers** with rotating chevron arrows so button vs. spoiler affordances are immediately distinct. Inside the `Retrieved Chunks` popup (`max-w-5xl`), render retrieved and near-miss citations in a responsive **2-column grid** (`grid-cols-1 md:grid-cols-2`). Clicking an inline `[n]` citation in the Arena auto-opens the `Retrieved Chunks` popup scrolled to that chunk.

Zero backend API changes, zero database/Alembic migrations, zero new npm or Python dependencies, and full preservation of `AGENTS.md` Baseline-First & Opt-In Configurability invariants.

---

### Dependencies & Guardrails
- **Zero new dependencies:** Implement `.chunkme-prose` and Charcoal Dark semantic tokens purely in `frontend/src/index.css` using Tailwind CSS v4 and CSS custom properties. Do **not** install `@tailwindcss/typography` or third-party theme libraries.
- **CSP `script-src 'self'` Compliance (Critical):** `src/chunk_me/middleware.py` enforces `Content-Security-Policy: ... script-src 'self'`. Do **NOT** add an inline executable `<script>` inside `frontend/index.html`.
- **HF Spaces Sandboxed Iframe Resilience:** Guard every `window.localStorage` and `window.sessionStorage` call with `try/catch`; never rely on cookies; preserve `h-screen overflow-hidden` scroll containment and zero horizontal overflow (`document.documentElement.scrollWidth <= window.innerWidth`) at `1440×900`, `1024×768`, and `390×844`.
- **Baseline-First & Opt-In Configurability UX Invariant:** Never hide, remove, or auto-enable opt-in RAG enhancements (`strip_headers_footers`, `normalize_dot_leaders`, `table_format="key_value"`, `include_figures`, `contextual_prefix`, reranking, parent hydration, custom instructions). Keep `Clean Baseline` vs `Customized` visibly labeled with a one-click reset path, and auto-expand optional disclosure sections whenever any non-baseline option is active or recommended by the Profiler.
- **Schema & SSE Invariants:** Preserve strict Pydantic schema parity in `frontend/src/api/types.ts`, `tsc -b` (`strict: true`), and native `fetch()` + `ReadableStream` SSE parsing with `AbortController`.
- **Rubric Synchronization:** Update `.agents/skills/review/references/ui-ux-rubric.md` during Milestone 23 implementation so future `ui-ux-reviewer` passes evaluate the Charcoal Dark NotebookLM token system and popup-button vs. spoiler affordances.

---

### Design System & Semantic Token Contract

Defined in `frontend/src/index.css` via a single `:root` CSS custom property block (`color-scheme: dark`):

| Token | Charcoal Dark (`:root`) | Usage |
| :--- | :--- | :--- |
| `--bg-canvas` | `#131314` | Outer shell backdrop, `Header`, `LoginGate` page bg, open Center Arena canvas |
| `--bg-pane` | `#1E1F20` | Floating `rounded-[20px]` sidepanels (`Left`, `Right`), composer pill & arena cards |
| `--bg-surface` | `#252628` | Answer columns, cards, drawers, modals, chart frames |
| `--bg-surface-elevated` | `#2D2F31` | Active items, popovers, tooltips, arrowless sidepanel popup buttons |
| `--bg-hover` | `#333538` | Ghost button & list-row hover states |
| `--border-subtle` | `rgba(255, 255, 255, 0.08)` | Hairline dividers & quiet interactive boundaries |
| `--border-strong` | `rgba(255, 255, 255, 0.14)` | Focused inputs, active modals, outlined control pills, key separators |
| `--text-primary` | `#E3E3E3` | Headings, answer prose, primary labels |
| `--text-secondary` | `#C4C7C5` | Section titles, secondary controls, descriptions |
| `--text-muted` | `#8E918F` | Timestamps, muted captions, placeholders |
| `--accent-primary` | `#A8C7FA` | Primary CTA fill, active tab text, focus ring |
| `--accent-on-primary` | `#062E6F` | Label/icon color on `--accent-primary` |
| `--accent-soft` | `rgba(168, 199, 250, 0.14)` | Active tab pill, selected source row, soft highlights |
| `--side-a` | `#38BDF8` | Side A dot, tag, chart series & eval bar |
| `--side-a-soft` | `rgba(56, 189, 248, 0.12)` | Side A subtle tonal tint |
| `--side-b` | `#A78BFA` | Side B dot, tag, chart series & eval bar |
| `--side-b-soft` | `rgba(167, 139, 250, 0.12)` | Side B subtle tonal tint |
| `--status-success` | `#34D399` | Ready / verified citation / Clean Baseline active |
| `--status-warning` | `#FBBF24` | Warnings / abstention / HITL awaiting approval |
| `--status-danger` | `#FB7185` | Errors / invalid citation / destructive actions (`text-[var(--bg-canvas)]` on solid fill for AA contrast) |

*(Status tokens are calibrated to meet WCAG AA `>= 4.5:1` contrast on Charcoal Dark surfaces and are reserved exclusively for real semantic states — never passive telemetry icons.)*

#### Typography & Markdown (`.chunkme-prose`)
- Replace all non-functional `prose prose-invert prose-sm` classes with a dedicated `.chunkme-prose` rule block in `frontend/src/index.css`:
  - Answer body: `0.9375rem` (`15px`), `line-height: 1.65`, comfortable paragraph spacing (`0.75rem`).
  - Clear `h1–h4` hierarchy, padded ordered/unordered lists, subtle left-bar blockquotes, tonal inline/fenced code blocks, and border-collapsed GFM tables with tonal headers.
- **NotebookLM-style inline citation chips:** Compact circular/pill footnote chips (`h-[18px] min-w-[18px] rounded-full px-1.5 text-[11px] font-medium`) using `--bg-surface-elevated` by default, tinted `--status-success` when verified and `--status-danger` when out-of-range, without jolting line-height.
- **Sentence-case titles:** Replace ubiquitous `text-xs font-semibold uppercase tracking-wider` pane/section titles with calm sentence-case `text-[13px] font-medium text-[var(--text-secondary)]`.
- **Scoped monospace:** Reserve `font-mono tabular-nums` strictly for numeric telemetry, latencies, tokens, costs, and short IDs — render mode names, strategy names, and timestamps in proportional sans.

---

### File Tree
```text
chunk_me/
├── .agents/skills/review/references/
│   └── ui-ux-rubric.md                                       # Sync Charcoal Dark tokens & Playwright checks
└── frontend/
    ├── index.html                                            # Single dark theme (NO inline executable script)
    ├── public/
    │   └── favicon.svg                                       # Monochrome 30° isometric ChunkMe cube favicon
    └── src/
        ├── index.css                                         # Single Charcoal Dark :root tokens, .chunkme-prose, .chunkme-logo motion
        └── components/
            ├── Header.tsx                                    # Slim borderless top bar, ChunkMeLogo, non-clickable usage readout
            ├── WorkbenchShell.tsx                            # Floating rounded-[20px] sidepanels, open Arena canvas, inert collapsed panels
            ├── LoginGate.tsx                                 # Centered calm card with isometric ChunkMeMark & primary CTA
            ├── ui/
            │   ├── ChunkMeLogo.tsx                           # Animated 30° isometric ChunkMeMark & wordmark
            │   ├── ConfirmModal.tsx                          # Elevated tonal modal surface & WCAG AA buttons
            │   ├── CopyButton.tsx                            # Tokenized ghost icon button
            │   ├── SectionModal.tsx                          # Arrowless SidepanelSectionButton & SectionModal popup primitives
            │   └── Tooltip.tsx                               # Elevated tonal tooltip surface
            ├── left-pane/
            │   ├── LeftPane.tsx                              # Floating Sources pane shell & hairline separators
            │   ├── DocumentSelector.tsx                      # Borderless tonal source rows with soft active highlight
            │   ├── ProfilerCard.tsx                          # Flattened structure summary without nested stat boxes
            │   ├── HitlApprovalCard.tsx                      # Calm tonal HITL card with clear Approve / Alternative actions
            │   ├── IndexList.tsx                             # Hairline-separated strategy list & calm status indicators
            │   ├── StrategyForm.tsx                          # Collapsible "Optional Enhancements (off in baseline)" disclosure
            │   ├── strategy-form/PreprocessingFields.tsx     # Auto-expanded when any enhancement is active or recommended
            │   └── DocumentInstructionsCard.tsx              # Flat tonal card matching Sources pane
            ├── center-pane/
            │   ├── CenterArenaPane.tsx                       # Unified px-4 lg:px-6 padding & floating rounded-3xl Gemini composer
            │   ├── ArenaControls.tsx                         # Single-row ~44px clickable setup summary bar
            │   ├── SuggestedQuestionsBar.tsx                 # Lightweight starter chips integrated above composer
            │   ├── ArenaHistoryList.tsx                      # Calm reading column rhythm
            │   ├── ArenaFeedDivider.tsx                      # Subtle hairline divider without nested bordered pills
            │   ├── ArenaBatchGroupCard.tsx                   # Lighter tonal batch container
            │   ├── ArenaRunCard.tsx                          # Flattened turn card (no border-l stripes); tonal Side A/B dots
            │   ├── StreamColumn.tsx                          # .chunkme-prose, NotebookLM citation chips, monochrome footer
            │   ├── PipelineConfigDrawer.tsx                  # Elevated floating sheet with Clean Baseline / Customized badge
            │   ├── pipeline-config/*                         # Flattened ModeSetup, FormPrimitives, Retrieval & Generation sections
            │   ├── BatchRunnerPanel.tsx                      # Tonal batch runner sheet & calm progress bars
            │   ├── BatchScorecard.tsx                        # Quiet summary scorecard without nested border soup
            │   ├── ExportEvalModal.tsx                       # Tokenized modal
            │   ├── RunConfigModal.tsx                        # Tokenized modal
            │   ├── SaveBenchmarkReportModal.tsx              # Tokenized modal
            │   └── ModelSelect.tsx                           # Tokenized dropdown & triggers
            ├── presets/
            │   ├── PresetBar.tsx                             # Calm inline preset selector
            │   └── ManagePresetsModal.tsx                    # Tokenized modal
            ├── right-pane/
            │   ├── RightTelemetryPane.tsx                    # Single consistent active tab accent across all 3 tabs
            │   ├── EvalVerdictCard.tsx                       # Popup view inside SectionModal; --side-a/--side-b bars
            │   ├── LatencyBreakdown.tsx                      # Inline spoiler collapsed by default with 1-line summary
            │   ├── ChunksInspector.tsx                       # 2-column citation grid inside max-w-5xl SectionModal
            │   ├── FigurePreview.tsx                         # Tokenized figure card
            │   ├── SessionBenchmarks.tsx                     # Tokenized benchmark summary list
            │   ├── VectorMap.tsx                             # Tokenized container & controls
            │   ├── VectorScatterPlot.tsx                     # CSS-variable SVG strokes/fills
            │   ├── VectorPointDetailCard.tsx                 # Tokenized detail card
            │   └── VectorMapFullscreenModal.tsx              # Tokenized fullscreen modal
            └── results/
                ├── ResultsReportPage.tsx                     # Calm report shell & suite filter bar
                ├── ReportHeaderActions.tsx                   # Streamlined sticky header (grouped secondary actions)
                ├── ReportConclusionsCard.tsx                 # .chunkme-prose Markdown conclusions card
                ├── ReportKpiStrip.tsx                        # Tonal KPI tiles without heavy borders
                ├── SavedReportsDirectory.tsx                 # Calm directory grid/list
                ├── TrialInspectorTable.tsx                   # Crisp Charcoal Dark table & .chunkme-prose expanded answers
                ├── PublishBenchmarkReportModal.tsx           # Tokenized modal
                └── charts/                                   # Migrate hardcoded SVG colors to CSS variables across all 7 charts + chartHelpers.ts
```

---

### Core Components & Workstreams

1. **Workstream 1 — Charcoal Dark Tokens, Prose Typography, Brand Mark & UI Primitives**
   - Keep a single `:root` Charcoal Dark CSS custom property block (`color-scheme: dark`), `.chunkme-prose`, `.chunkme-cite-chip*`, `.chunkme-logo` isometric hover motion, and calm scrollbars in `frontend/src/index.css` while preserving `prefers-reduced-motion` (zero inline executable `<script>` in `frontend/index.html`).
   - Build `ui/ChunkMeLogo.tsx` (`ChunkMeMark`, `ChunkMeLogo`) and update `public/favicon.svg`, `ui/SectionModal.tsx` (`SidepanelSectionButton`, `SectionModal`), `ui/Tooltip.tsx`, `ui/ConfirmModal.tsx`, and `ui/CopyButton.tsx` to consume semantic tokens.

2. **Workstream 2 — Floating Sidepanels, Minimal Header & Calm Left Sources Pane**
   - Slim `Header.tsx` into a borderless `48px` bar sitting directly on `--bg-canvas`: drop the tagline pill, use `ChunkMeLogo`, keep admin usage telemetry as a non-clickable monochrome status readout, and convert `Results`, role chip, and `Sign out` to quiet ghost actions.
   - Convert `WorkbenchShell.tsx` to NotebookLM-style floating `rounded-[20px]` sidepanels (`Left`, `Right`) with `inert` on collapsed wrappers and conditional `8px` gutters, framing an open borderless Center Arena canvas.
   - Restyle `LeftPane.tsx` and child components: `Documents`, `Human-in-the-loop approval`, `Indexed strategies`, and `Document instructions` as compact arrowless `SidepanelSectionButton` popup triggers opening `SectionModal`, and `Document structure` (`ProfilerCard.tsx`) as an inline collapsible spoiler. Keep active-index polling inside `useLeftPaneDocuments.ts` so background progress updates live on the `Indexed strategies` button badge while closed. Inside popups, render borderless tonal document rows (`DocumentSelector.tsx`), calm `HitlApprovalCard.tsx` and `DocumentInstructionsCard.tsx`, and a collapsible `"Optional Enhancements (off in baseline)"` disclosure in `StrategyForm.tsx` / `PreprocessingFields.tsx` (auto-expanded when any enhancement is enabled or recommended by the Profiler).

3. **Workstream 3 — Compact Arena Bar, Readable Answer Feed, Drawers & Floating Gemini Composer**
   - Collapse `ArenaControls.tsx` from 3 stacked rows into a single `~44px` bar: left clickable **Setup Summary Pill** (`Mode · Model/Strategy summary` + active customization count) that opens `PipelineConfigDrawer`; right quiet `Doc Rules`, `Batch`, and `Clear` controls.
   - Unify horizontal padding (`px-4 lg:px-6`) across `ArenaControls`, `ArenaHistoryList`, and the composer in `CenterArenaPane.tsx`.
   - Upgrade the composer to a centered (`max-w-4xl`), floating `rounded-3xl` Gemini-style input (`bg-[var(--bg-pane)] border-[var(--border-strong)]`) with an integrated Suggestions trigger, `Judge: Off` indicator when disabled, and circular primary Send/Stop button. Display `SuggestedQuestionsBar.tsx` as lightweight horizontal starter chips directly above the composer.
   - Flatten `ArenaBatchGroupCard.tsx`, `ArenaRunCard.tsx`, `ArenaFeedDivider.tsx`, and `StreamColumn.tsx`: eliminate 3–5 nested card borders and `border-l-[3px]` stripes; distinguish Side A vs B with 8px `--side-a` / `--side-b` dots and subtle tonal tags; render Markdown with `.chunkme-prose` and compact NotebookLM inline citation chips; use a calm monochrome single-line metrics footer.
   - Restyle `PipelineConfigDrawer.tsx`, `pipeline-config/*`, `BatchRunnerPanel.tsx`, `BatchScorecard.tsx`, `ModelSelect.tsx`, `presets/*`, and Arena modals (`ExportEvalModal`, `RunConfigModal`, `SaveBenchmarkReportModal`) onto elevated tonal surfaces with crisp `Clean Baseline` / `Customized` affordances.

4. **Workstream 4 — Right Telemetry Studio & Tokenized Vector Map**
   - Unify `RightTelemetryPane.tsx` tab styling around a single active accent token (`--accent-soft` + `--accent-primary`) across `Inspector`, `Vector Map`, and `Benchmarks`.
   - Render `Judge Verdict` and `Retrieved Chunks` in `RightTelemetryPane.tsx` as compact arrowless `SidepanelSectionButton` triggers opening `SectionModal` popups (`EvalVerdictCard.tsx`, `ChunksInspector.tsx`), and keep `Latency Waterfall` (`LatencyBreakdown.tsx`) as an inline collapsible spoiler (collapsed by default with a 1-line summary `Retrieval 142ms · A 1.8s vs B 2.4s`).
   - Display retrieved and near-miss citations inside the `Retrieved Chunks` popup (`max-w-5xl`) in a responsive 2-column grid (`grid-cols-1 md:grid-cols-2`).
   - Clicking an inline `[n]` citation auto-switches to `Inspector` and opens the `Retrieved Chunks` popup scrolled to and highlighting `[n]`.
   - Flatten `EvalVerdictCard.tsx`, `LatencyBreakdown.tsx`, `ChunksInspector.tsx`, `FigurePreview.tsx`, and `SessionBenchmarks.tsx` with hairline separators instead of nested boxed cards while preserving near-miss cutoff framing.
   - Replace hardcoded dark SVG fills/strokes across `VectorMap.tsx`, `VectorScatterPlot.tsx`, `VectorPointDetailCard.tsx`, and `VectorMapFullscreenModal.tsx` with semantic CSS variables.

5. **Workstream 5 — `LoginGate`, `/results` Benchmark Reports, SVG Charts & Rubric Sync**
   - Restyle `LoginGate.tsx` as a centered calm card on `--bg-canvas` with `ChunkMeMark` and a crisp primary action button.
   - Restyle `ResultsReportPage.tsx`, `ReportHeaderActions.tsx` (streamlined sticky header with grouped secondary actions), `ReportConclusionsCard.tsx` (`.chunkme-prose`), `ReportKpiStrip.tsx` (tonal KPI tiles), `SavedReportsDirectory.tsx`, `TrialInspectorTable.tsx` (`.chunkme-prose` expanded answers + clean Charcoal Dark table surfaces), and `PublishBenchmarkReportModal.tsx`.
   - Migrate hardcoded dark SVG colors across all 7 charts (`FailureTaxonomyChart`, `QualityCostParetoChart`, `QuerySuiteHeatmap`, `StageLatencyChart`, `SuiteLatencyChart`, `SuiteQualityChart`, `SuiteVerdictChart`) and `chartHelpers.ts` to CSS-variable tokens.
   - Update `.agents/skills/review/references/ui-ux-rubric.md` Section 1 & Section 2 to reflect the Charcoal Dark NotebookLM design system and popup-button vs. spoiler affordances.

---

### Verification Steps & Definition of Done
1. `cd frontend && npm run build` (`tsc -b && vite build`) passes with zero TypeScript or bundling errors.
2. `uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest` passes cleanly (ensuring no regressions or CSP/header conflicts).
3. Live Playwright inspection via `review` skill `ui-ux-reviewer` on **Charcoal Dark** at `1440×900`, `1024×768` (HF Spaces iframe), and `390×844` on `/`, `LoginGate`, and `/results`, confirming:
   - Zero horizontal overflow (`document.documentElement.scrollWidth <= window.innerWidth`).
   - Zero uncaught `pageerror`, `console.error`, or CSP violation warnings (verifying no inline executable script errors).
   - `VectorScatterPlot` and all 7 `/results` SVG charts render legible axes, gridlines, labels, tooltips, and series contrast.
   - Single-row `ArenaControls` opens `PipelineConfigDrawer` (showing `Clean Baseline` / `Defaults` / `Customized`), arrowless popup buttons (`Documents`, `HITL`, `Indexed strategies`, `Document instructions`, `Judge Verdict`, 2-column `Retrieved Chunks`) open `SectionModal` popups (with inline citation clicks auto-opening `Retrieved Chunks`), inline spoilers (`Document structure`, `Latency Waterfall`) toggle cleanly with chevron arrows, and Baseline-First opt-in controls remain clearly labeled and reachable.
4. Append Milestone 23 entry to `docs/DEV_LOG.md` and mark Milestone 23 `Done` in `docs/PLAN.md`.

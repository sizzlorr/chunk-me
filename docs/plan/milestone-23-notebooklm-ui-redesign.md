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
1. **Dual Theme (Charcoal Dark + Paper Light Toggle):** Ship both NotebookLM-inspired **Charcoal Dark** (`#131314` / `#1E1F20`) and **Paper Light** (`#F0F4F9` / `#FFFFFF`), defaulting to system `prefers-color-scheme` and persisting explicit choices in `localStorage`.
2. **Full-App Scope:** Redesign the entire frontend — 3-pane Workbench (`WorkbenchShell`, `Header`, `LeftPane`, `CenterArenaPane`, `RightTelemetryPane`, `presets`), `LoginGate`, and `/results` benchmark report pages & SVG charts — plus sync `.agents/skills/review/references/ui-ux-rubric.md`.
3. **Floating Rounded Sidepanels & Open Arena Canvas:** Adopt NotebookLM-style floating `rounded-[20px]` sidepanels (`Left`, `Right`) on a subtle canvas with compact `8px` gutters on desktop (`lg+`), collapsing cleanly into slide-over sheets on narrow/mobile viewports; let the center **Arena** fly directly on `--bg-canvas` without outer pane boundaries, while keeping `Config`, `Doc Rules`, `Batch`, and `Clear` controls as crisp bordered pills.
4. **Compact Arena & Telemetry Defaults:** Collapse `ArenaControls` from 3 stacked rows into a single clickable setup summary bar (~44px) that opens `PipelineConfigDrawer`.
5. **Sidepanel Spoiler-to-Button Popup Model:** Hide `Documents` and `Indexed strategies` alongside `Human-in-the-loop approval`, `Document instructions`, `Judge Verdict`, and `Retrieved Chunks` as compact arrowless **Buttons** (`SidepanelSectionButton`) opening elevated centered **Popup Modals** (`SectionModal`); keep `Document structure` (`ProfilerCard`) and `Latency Waterfall` (`LatencyBreakdown`) as inline collapsible **spoilers** with rotating chevron arrows so button vs. spoiler affordances are immediately distinct. Inside the `Retrieved Chunks` popup (`max-w-5xl`), render retrieved and near-miss citations in a responsive **2-column grid** (`grid-cols-1 md:grid-cols-2`). Clicking an inline `[n]` citation in the Arena auto-opens the `Retrieved Chunks` popup scrolled to that chunk.

Zero backend API changes, zero database/Alembic migrations, zero new npm or Python dependencies, and full preservation of `AGENTS.md` Baseline-First & Opt-In Configurability invariants.

---

### Dependencies & Guardrails
- **Zero new dependencies:** Implement `.chunkme-prose` and dual-theme semantic tokens purely in `frontend/src/index.css` using Tailwind CSS v4 and CSS custom properties. Do **not** install `@tailwindcss/typography` or third-party theme libraries.
- **CSP `script-src 'self'` Compliance (Critical):** `src/chunk_me/middleware.py` enforces `Content-Security-Policy: ... script-src 'self'`. Do **NOT** add an inline `<script>` inside `frontend/index.html` for theme initialization — it will be blocked by CSP and produce console errors. Instead:
  - Define default `:root` tokens paired with `@media (prefers-color-scheme: light)` and `@media (prefers-color-scheme: dark)` in `frontend/src/index.css` so initial paint matches OS preference with zero inline JS.
  - Call a synchronous `initTheme()` at the top of `frontend/src/main.tsx` that reads `localStorage` inside `try/catch`, applies `document.documentElement.dataset.theme = "dark" | "light"` + `color-scheme`, and syncs `<meta name="theme-color">`.
- **HF Spaces Sandboxed Iframe Resilience:** Guard every `window.localStorage` and `window.matchMedia` call with `try/catch`; never rely on cookies; preserve `h-screen overflow-hidden` scroll containment and zero horizontal overflow (`document.documentElement.scrollWidth <= window.innerWidth`) at `1440×900`, `1024×768`, and `390×844`.
- **Baseline-First & Opt-In Configurability UX Invariant:** Never hide, remove, or auto-enable opt-in RAG enhancements (`strip_headers_footers`, `normalize_dot_leaders`, `table_format="key_value"`, `include_figures`, `contextual_prefix`, reranking, parent hydration, custom instructions). Keep `Clean Baseline` vs `Customized` visibly labeled with a one-click reset path, and auto-expand optional disclosure sections whenever any non-baseline option is active or recommended by the Profiler.
- **Schema & SSE Invariants:** Preserve strict Pydantic schema parity in `frontend/src/api/types.ts`, `tsc -b` (`strict: true`), and native `fetch()` + `ReadableStream` SSE parsing with `AbortController`.
- **Rubric Synchronization:** Update `.agents/skills/review/references/ui-ux-rubric.md` during Milestone 23 implementation so future `ui-ux-reviewer` passes evaluate the new dual-theme NotebookLM token system and inspect both themes.

---

### Design System & Semantic Token Contract

Defined in `frontend/src/index.css` via CSS custom properties keyed off `[data-theme="dark"]` / `[data-theme="light"]` (with `@media (prefers-color-scheme: ...)` defaults when `data-theme` is unset):

| Token | Charcoal Dark (`dark`) | Paper Light (`light`) | Usage |
| :--- | :--- | :--- | :--- |
| `--bg-canvas` | `#131314` | `#F0F4F9` | Outer shell backdrop, `Header`, `LoginGate` page bg |
| `--bg-pane` | `#1E1F20` | `#FFFFFF` | Floating `rounded-[20px]` panes (`Left`, `Center`, `Right`) |
| `--bg-surface` | `#252628` | `#F8FAFD` | Answer columns, cards, drawers, modals, chart frames |
| `--bg-surface-elevated` | `#2D2F31` | `#EEF3F8` | Gemini composer pill, active items, popovers, tooltips |
| `--bg-hover` | `#333538` | `#E3EAF2` | Ghost button & list-row hover states |
| `--border-subtle` | `rgba(255, 255, 255, 0.08)` | `rgba(15, 23, 42, 0.08)` | Hairline dividers & quiet interactive boundaries |
| `--border-strong` | `rgba(255, 255, 255, 0.14)` | `rgba(15, 23, 42, 0.15)` | Focused inputs, active modals, key separators |
| `--text-primary` | `#E3E3E3` | `#1F1F1F` | Headings, answer prose, primary labels |
| `--text-secondary` | `#C4C7C5` | `#444746` | Section titles, secondary controls, descriptions |
| `--text-muted` | `#8E918F` | `#747775` | Timestamps, muted captions, placeholders |
| `--accent-primary` | `#A8C7FA` | `#1A73E8` | Primary CTA fill, active tab text, focus ring |
| `--accent-on-primary` | `#062E6F` | `#FFFFFF` | Label/icon color on `--accent-primary` |
| `--accent-soft` | `rgba(168, 199, 250, 0.14)` | `rgba(26, 115, 232, 0.10)` | Active tab pill, selected source row, soft highlights |
| `--side-a` | `#38BDF8` | `#0284C7` | Side A dot, tag, chart series & eval bar |
| `--side-a-soft` | `rgba(56, 189, 248, 0.12)` | `rgba(2, 132, 199, 0.10)` | Side A subtle tonal tint |
| `--side-b` | `#A78BFA` | `#7C3AED` | Side B dot, tag, chart series & eval bar |
| `--side-b-soft` | `rgba(167, 139, 250, 0.12)` | `rgba(124, 58, 237, 0.10)` | Side B subtle tonal tint |
| `--status-success` | `#34D399` | `#059669` | Ready / verified citation / Clean Baseline active |
| `--status-warning` | `#FBBF24` | `#D97706` | Warnings / abstention / HITL awaiting approval |
| `--status-danger` | `#FB7185` | `#E11D48` | Errors / invalid citation / destructive actions |

*(Status tokens are calibrated to meet WCAG AA `>= 4.5:1` contrast against both themes and are reserved exclusively for real semantic states — never passive telemetry icons.)*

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
│   └── ui-ux-rubric.md                                       # Sync design language & dual-theme Playwright checks
└── frontend/
    ├── index.html                                            # Remove hardcoded class="dark" & slate-950; bind CSS vars (NO inline script)
    └── src/
        ├── main.tsx                                          # Call synchronous initTheme() before React render
        ├── index.css                                         # Semantic Dark/Light CSS tokens, .chunkme-prose, calm scrollbars
        ├── utils/
        │   └── theme.ts                                      # ThemeMode, ResolvedTheme, initTheme(), useTheme(), chunkme_theme storage
        └── components/
            ├── Header.tsx                                    # Slim borderless top bar, ThemeToggle, ghost actions
            ├── WorkbenchShell.tsx                            # Floating rounded-[20px] panes on --bg-canvas with 8px gutters
            ├── LoginGate.tsx                                 # Centered calm card with ThemeToggle & primary CTA
            ├── ui/
            │   ├── ConfirmModal.tsx                          # Elevated tonal modal surface & calm primary/danger buttons
            │   ├── CopyButton.tsx                            # Tokenized ghost icon button
            │   ├── SectionModal.tsx                          # SidepanelSectionButton & elevated SectionModal popup primitives
            │   ├── ThemeToggle.tsx                           # Compact System / Light / Dark switcher primitive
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
            │   ├── EvalVerdictCard.tsx                       # Open by default; flattened metric rows w/ --side-a/--side-b bars
            │   ├── LatencyBreakdown.tsx                      # Collapsed by default with 1-line timing summary
            │   ├── ChunksInspector.tsx                       # Hairline-separated chunk items & calm near-miss cutoff
            │   ├── FigurePreview.tsx                         # Tokenized figure card
            │   ├── SessionBenchmarks.tsx                     # Tokenized benchmark summary list
            │   ├── VectorMap.tsx                             # Dual-theme container & controls
            │   ├── VectorScatterPlot.tsx                     # CSS-variable SVG strokes/fills for Dark & Light parity
            │   ├── VectorPointDetailCard.tsx                 # Tokenized detail card
            │   └── VectorMapFullscreenModal.tsx              # Tokenized fullscreen modal
            └── results/
                ├── ResultsReportPage.tsx                     # Calm report shell & suite filter bar
                ├── ReportHeaderActions.tsx                   # Streamlined sticky header (grouped secondary actions)
                ├── ReportConclusionsCard.tsx                 # .chunkme-prose Markdown conclusions card
                ├── ReportKpiStrip.tsx                        # Tonal KPI tiles without heavy borders
                ├── SavedReportsDirectory.tsx                 # Calm directory grid/list
                ├── TrialInspectorTable.tsx                   # Crisp dual-theme table & .chunkme-prose expanded answers
                ├── PublishBenchmarkReportModal.tsx           # Tokenized modal
                └── charts/                                   # Migrate hardcoded dark SVG colors to CSS variables across all 7 charts + chartHelpers.ts
```

---

### Core Components & Workstreams

1. **Workstream 1 — Theme System, Semantic Tokens, Prose Typography & UI Primitives**
   - Create `frontend/src/utils/theme.ts` supporting `ThemeMode = "system" | "light" | "dark"`, `ResolvedTheme = "light" | "dark"`, `initTheme()`, and `useTheme()` with `chunkme_theme` persistence in `localStorage` (wrapped in `try/catch`), a `matchMedia("(prefers-color-scheme: dark)")` listener, and `<meta name="theme-color">` synchronization.
   - Remove hardcoded `class="dark"` and `bg-slate-950 text-slate-100` from `frontend/index.html` without adding any inline `<script>` (CSP `script-src 'self'` safe).
   - Call `initTheme()` synchronously at the top of `frontend/src/main.tsx` before mounting React.
   - Add Charcoal Dark and Paper Light CSS custom properties, `.chunkme-prose`, compact footnote citation styles, and calm scrollbars in `frontend/src/index.css` while preserving `prefers-reduced-motion`.
   - Build `ui/ThemeToggle.tsx` and update `ui/Tooltip.tsx`, `ui/ConfirmModal.tsx`, and `ui/CopyButton.tsx` to consume semantic tokens.

2. **Workstream 2 — Floating Shell, Minimal Header & Calm Left Sources Pane**
   - Slim `Header.tsx` into a borderless `48px` bar sitting directly on `--bg-canvas`: drop the tagline pill, add `ThemeToggle`, and convert `Results`, role chip, admin usage telemetry (monochrome text + subtle semantic dot), and `Sign out` to quiet ghost actions.
   - Convert `WorkbenchShell.tsx` to NotebookLM-style floating `rounded-[20px]` panes (`bg-[var(--bg-pane)] p-2 gap-2`) with calibrated desktop widths (`276–320px` at `lg/xl`, `340px` at `2xl`) to preserve generous Side A/B reading width on `1024×768` and `1440×900`; preserve smooth collapse toggles and mobile backdrop sheets.
   - Restyle `LeftPane.tsx` and child components: `Documents`, `Human-in-the-loop approval`, `Indexed strategies`, and `Document instructions` as compact arrowless `SidepanelSectionButton` popup triggers opening `SectionModal`, and `Document structure` (`ProfilerCard.tsx`) as an inline collapsible spoiler. Lift active-index polling into `LeftPane.tsx` so background progress updates live on the `Indexed strategies` button badge while closed. Inside popups, render borderless tonal document rows (`DocumentSelector.tsx`), calm `HitlApprovalCard.tsx` and `DocumentInstructionsCard.tsx`, and a collapsible `"Optional Enhancements (off in baseline)"` disclosure in `StrategyForm.tsx` / `PreprocessingFields.tsx` (auto-expanded when any enhancement is enabled or recommended by the Profiler).

3. **Workstream 3 — Compact Arena Bar, Readable Answer Feed, Drawers & Floating Gemini Composer**
   - Collapse `ArenaControls.tsx` from 3 stacked rows into a single `~44px` bar: left clickable **Setup Summary Pill** (`Mode · Model/Strategy summary` + active customization count) that opens `PipelineConfigDrawer`; right quiet `Doc Rules`, `Batch`, and `Clear` controls.
   - Unify horizontal padding (`px-4 lg:px-6`) across `ArenaControls`, `ArenaHistoryList`, and the composer in `CenterArenaPane.tsx`.
   - Upgrade the composer to a centered (`max-w-4xl`), floating `rounded-3xl` Gemini-style input (`bg-[var(--bg-surface-elevated)]`) with an integrated Suggestions trigger, `Judge: Off` indicator when disabled, and circular primary Send/Stop button. Display `SuggestedQuestionsBar.tsx` as lightweight horizontal starter chips directly above the composer.
   - Flatten `ArenaBatchGroupCard.tsx`, `ArenaRunCard.tsx`, `ArenaFeedDivider.tsx`, and `StreamColumn.tsx`: eliminate 3–5 nested card borders and `border-l-[3px]` stripes; distinguish Side A vs B with 8px `--side-a` / `--side-b` dots and subtle tonal tags; render Markdown with `.chunkme-prose` and compact NotebookLM inline citation chips; use a calm monochrome single-line metrics footer.
   - Restyle `PipelineConfigDrawer.tsx`, `pipeline-config/*`, `BatchRunnerPanel.tsx`, `BatchScorecard.tsx`, `ModelSelect.tsx`, `presets/*`, and Arena modals (`ExportEvalModal`, `RunConfigModal`, `SaveBenchmarkReportModal`) onto elevated tonal surfaces with crisp `Clean Baseline` / `Customized` affordances.

4. **Workstream 4 — Right Telemetry Studio & Dual-Theme Vector Map**
   - Unify `RightTelemetryPane.tsx` tab styling around a single active accent token (`--accent-soft` + `--accent-primary`) across `Inspector`, `Vector Map`, and `Benchmarks`.
   - Render `Judge Verdict` and `Retrieved Chunks` in `RightTelemetryPane.tsx` as compact arrowless `SidepanelSectionButton` triggers opening `SectionModal` popups (`EvalVerdictCard.tsx`, `ChunksInspector.tsx`), and keep `Latency Waterfall` (`LatencyBreakdown.tsx`) as an inline collapsible spoiler (collapsed by default with a 1-line summary `Retrieval 142ms · A 1.8s vs B 2.4s`).
   - Display retrieved and near-miss citations inside the `Retrieved Chunks` popup (`max-w-5xl`) in a responsive 2-column grid (`grid-cols-1 md:grid-cols-2`).
   - Clicking an inline `[n]` citation auto-switches to `Inspector` and opens the `Retrieved Chunks` popup scrolled to and highlighting `[n]`.
   - Flatten `EvalVerdictCard.tsx`, `LatencyBreakdown.tsx`, `ChunksInspector.tsx`, `FigurePreview.tsx`, and `SessionBenchmarks.tsx` with hairline separators instead of nested boxed cards while preserving near-miss cutoff framing.
   - Replace hardcoded dark SVG fills/strokes across `VectorMap.tsx`, `VectorScatterPlot.tsx`, `VectorPointDetailCard.tsx`, and `VectorMapFullscreenModal.tsx` with semantic CSS variables so PCA scatter plots remain crisp in both Charcoal Dark and Paper Light themes.

5. **Workstream 5 — `LoginGate`, `/results` Benchmark Reports, SVG Charts & Rubric Sync**
   - Restyle `LoginGate.tsx` as a centered calm card on `--bg-canvas` with `ThemeToggle` and a crisp primary action button.
   - Restyle `ResultsReportPage.tsx`, `ReportHeaderActions.tsx` (streamlined sticky header with grouped secondary actions), `ReportConclusionsCard.tsx` (`.chunkme-prose`), `ReportKpiStrip.tsx` (tonal KPI tiles), `SavedReportsDirectory.tsx`, `TrialInspectorTable.tsx` (`.chunkme-prose` expanded answers + clean dual-theme table surfaces), and `PublishBenchmarkReportModal.tsx`.
   - Migrate hardcoded dark SVG colors across all 7 charts (`FailureTaxonomyChart`, `QualityCostParetoChart`, `QuerySuiteHeatmap`, `StageLatencyChart`, `SuiteLatencyChart`, `SuiteQualityChart`, `SuiteVerdictChart`) and `chartHelpers.ts` to CSS-variable tokens verified for contrast in both themes.
   - Update `.agents/skills/review/references/ui-ux-rubric.md` Section 1 & Section 2 to reflect the dual-theme NotebookLM design system and dual-theme Playwright inspection expectations.

---

### Verification Steps & Definition of Done
1. `cd frontend && npm run build` (`tsc -b && vite build`) passes with zero TypeScript or bundling errors.
2. `uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest` passes cleanly (ensuring no regressions or CSP/header conflicts).
3. Live Playwright inspection via `review` skill `ui-ux-reviewer` across **both Charcoal Dark and Paper Light themes** at `1440×900`, `1024×768` (HF Spaces iframe), and `390×844` on `/`, `LoginGate`, and `/results`, confirming:
   - Zero horizontal overflow (`document.documentElement.scrollWidth <= window.innerWidth`).
   - Zero uncaught `pageerror`, `console.error`, or CSP violation warnings (verifying no inline script errors).
   - Theme toggle switches cleanly, persists across reload, and degrades safely when `localStorage` throws.
   - `VectorScatterPlot` and all 7 `/results` SVG charts render legible axes, gridlines, labels, tooltips, and series contrast in both themes.
   - Single-row `ArenaControls` opens `PipelineConfigDrawer`, arrowless popup buttons (`Documents`, `HITL`, `Indexed strategies`, `Document instructions`, `Judge Verdict`, 2-column `Retrieved Chunks`) open `SectionModal` popups (with inline citation clicks auto-opening `Retrieved Chunks`), inline spoilers (`Document structure`, `Latency Waterfall`) toggle cleanly with chevron arrows, and Baseline-First opt-in controls (`Clean Baseline`, `StrategyForm` enhancements, `Doc Rules`) remain clearly labeled and reachable.
4. Append Milestone 23 entry to `docs/DEV_LOG.md` and mark Milestone 23 `Done` in `docs/PLAN.md`.

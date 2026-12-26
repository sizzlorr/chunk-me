# Implementation Plan: NotebookLM / Gemini-Inspired Compact UI Redesign

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m23-notebooklm-ui-redesign`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| Foundation & UI Primitives | `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/index.css`, `frontend/src/App.tsx`, `frontend/src/utils/safeMarkdown.tsx`, `frontend/src/components/ui/*` | Single Charcoal Dark semantic tokens, `.chunkme-prose`, `ChunkMeLogo`, `SectionModal`, tokenized primitives |
| Shell, Left Pane & Presets | `frontend/src/components/Header.tsx`, `WorkbenchShell.tsx`, `left-pane/*`, `presets/*` | Slim borderless header, floating `rounded-[20px]` panes, calm sources pane, collapsible Baseline-First enhancements |
| Center Arena & Drawers | `frontend/src/components/center-pane/*` | Single-row `ArenaControls`, unified padding, floating `rounded-3xl` composer, flattened run cards, `.chunkme-prose`, NotebookLM citation chips, tokenized drawers/modals |
| Right Telemetry & Vector Map | `frontend/src/components/right-pane/*` | Unified tab accent, popup buttons for `Judge Verdict` & 2-col `Retrieved Chunks`, inline collapsed-by-default `Latency Waterfall` spoiler, tokenized `VectorScatterPlot` |
| Auth, Results & Rubric | `frontend/src/components/LoginGate.tsx`, `results/*`, `results/charts/*`, `.agents/skills/review/references/ui-ux-rubric.md` | Charcoal Dark `LoginGate`, `/results` pages, `.chunkme-prose`, 7 tokenized SVG charts, synced review rubric |

## 2. Ordered Implementation Checklist
- [x] **1.** Workstream 1 — Theme system (`frontend/src/utils/theme.ts`), CSP-safe `frontend/index.html` & `frontend/src/main.tsx`, semantic tokens + `.chunkme-prose` in `frontend/src/index.css`, `App.tsx`, `safeMarkdown.tsx`, and `ui/{ThemeToggle,Tooltip,ConfirmModal,CopyButton}.tsx`
- [x] **2.** Workstream 2 — `Header.tsx`, `WorkbenchShell.tsx`, `left-pane/*`, and `presets/*`
- [x] **3.** Workstream 3 — `center-pane/*` (compact `ArenaControls`, floating composer, flattened cards, `.chunkme-prose`, citation chips, drawers, modals, `ModelSelect`, `useSuggestedQuestions`)
- [x] **4.** Workstream 4 — `right-pane/*` (unified tabs, flattened `EvalVerdictCard`, collapsed-by-default `LatencyBreakdown`, `ChunksInspector`, `FigurePreview`, `SessionBenchmarks`, dual-theme `VectorMap` / `VectorScatterPlot`)
- [x] **5.** Workstream 5 — `LoginGate.tsx`, `results/*`, all 7 SVG charts + `chartHelpers.ts`, and `.agents/skills/review/references/ui-ux-rubric.md`
- [x] **6.** Stale-class audit (`bg-slate-950`, `bg-slate-900`, `border-slate-800`, `text-slate-100`, `prose-invert` in `frontend/src/`)
- [x] **7.** Run all quality gates (`uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest`, `cd frontend && npm run build`)
- [x] **8.** Update M23 requirements docs (`docs/plan/milestone-23-notebooklm-ui-redesign.md`, `docs/features/m23-notebooklm-ui-redesign/{spec,plan}.md`, `.agents/skills/review/references/ui-ux-rubric.md`) for sidepanel spoiler-to-button popups
- [x] **9.** Create `frontend/src/components/ui/SectionModal.tsx` (`SidepanelSectionButton` + `SectionModal` with `z-[45]` layering & topmost-dialog `Escape` handling)
- [x] **10.** Refactor `LeftPane.tsx`, `DocumentSelector.tsx`, `ProfilerCard.tsx`, `HitlApprovalCard.tsx`, `IndexList.tsx`, and `DocumentInstructionsCard.tsx` to compact button-to-popup sections with lifted active-index polling
- [x] **11.** Refactor `RightTelemetryPane.tsx`, `EvalVerdictCard.tsx`, `LatencyBreakdown.tsx`, and `ChunksInspector.tsx` to compact button-to-popup sections with citation-click auto-open
- [x] **12.** Re-run stale-class audit and all quality gates (`ruff`, `mypy`, `pytest`, `npm run build`) and commit
- [x] **13.** Sidepanel refinements: arrowless button styling on `SidepanelSectionButton`, restore `Document structure` & `Latency Waterfall` as inline spoilers, and switch `Retrieved Chunks` popup (`max-w-5xl`) to 2-column citation grid
- [x] **14.** Open floating Arena canvas: remove outer pane borders/bg/divider on Center Arena (`WorkbenchShell`, `CenterArenaPane`, `ArenaControls`) while keeping `Config`, `Doc Rules`, `Batch`, and `Clear` as crisp bordered pill buttons
- [x] **15.** Charcoal Dark only cleanup: remove Paper Light theme, `ThemeToggle`, and `utils/theme.ts`; streamline `frontend/src/index.css` to a single `:root` token block and sync `ui-ux-rubric.md`

## 3. Verification Commands
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- **CSP `script-src 'self'`:** Never inject inline `<script>` inside `frontend/index.html`.
- **Sandboxed iframe:** Guard every `localStorage` and `matchMedia` call in `try/catch`.
- **Phantom gutter:** Only apply horizontal margin on desktop side-pane wrappers when that pane is open (`leftOpen` / `rightOpen`).
- **Dual-theme note (resolved):** Per Step 15, Paper Light, `ThemeToggle`, and `frontend/src/utils/theme.ts` were removed in favor of a single Charcoal Dark `:root` token block.

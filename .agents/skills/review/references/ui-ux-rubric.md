# UI/UX Review Rubric (`chunk_me`)

Use this rubric during `ui-ux-reviewer` reviews to evaluate touched `frontend/` changes objectively via static code inspection and, when available, live Playwright MCP inspection against the built SPA.

---

## 1. `chunk_me` Design Language & Surfaces

- **Dual-Theme Palette & Semantic Tokens:** NotebookLM / Gemini-inspired dual theme defined in `frontend/src/index.css` supporting **Charcoal Dark** (`:root[data-theme="dark"]`) and **Paper Light** (`:root[data-theme="light"]` / `prefers-color-scheme: light`). Always style surfaces, borders, text, accents, status states, shadows, and charts via semantic CSS variables rather than hardcoded dark-only palette classes (`slate-*`, `cyan-*`, `indigo-*`, `violet-*`, `emerald-*`, `amber-*`, `rose-*`, or hardcoded dark SVG hex/rgba values):
  - Surfaces: `--bg-canvas`, `--bg-pane`, `--bg-surface`, `--bg-surface-elevated`, `--bg-hover`, `--bg-scrim`, `--code-bg`
  - Borders & Shadows: `--border-subtle`, `--border-strong`, `--shadow-pane`, `--shadow-floating`
  - Text: `--text-primary`, `--text-secondary`, `--text-muted`
  - Accents & Status: `--accent-primary`, `--accent-on-primary`, `--accent-soft`, `--side-a`, `--side-a-soft`, `--side-b`, `--side-b-soft`, `--status-success`, `--status-success-soft`, `--status-warning`, `--status-warning-soft`, `--status-danger`, `--status-danger-soft`
  - Charts: `--chart-grid`, `--chart-axis`, `--chart-label`, `--chart-point-muted`, `--chart-series-1..6`
- **Floating Pane Geometry & Typography:** Calm floating panes use `rounded-[20px]` (or `rounded-[24px]` for auth/modal shells), hairline `border-[var(--border-subtle)]`, `--bg-pane` on `--bg-canvas`, and `[box-shadow:var(--shadow-pane)]`. Body typography uses `Inter`, sentence-case section titles (`text-[13px] font-medium text-[var(--text-secondary)]`), and `font-mono` reserved for numeric, latency, token, and budget readouts.
- **Markdown & Prose Styling:** Use `.chunkme-prose` (defined in `frontend/src/index.css`) for rendered Markdown answers, report conclusions, and citations — never `prose-invert`, which breaks Paper Light contrast.
- **CSP Compliance (`script-src 'self'`):** Never introduce inline `<script>` tags (including theme bootstrap scripts) in `index.html`; theme initialization and persistence must stay inside external bundled TypeScript modules (`frontend/src/utils/theme.ts`) under `script-src 'self'`.
- **Core Surfaces:**
  - `LoginGate` (`frontend/src/components/LoginGate.tsx`): Centered calm card with top-right `ThemeToggle` and SVG logo using `stroke="var(--bg-pane)"`.
  - 3-pane collapsible `WorkbenchShell` (`frontend/src/components/WorkbenchShell.tsx`): `Header` (with `ThemeToggle`), `LeftPane` (arrowless popup buttons for `Documents`, `HITL`, `Indexed strategies`, and `Document instructions`, plus inline `Document structure` spoiler), `CenterArenaPane` (compact single-row `ArenaControls`, run cards, `StreamColumn`, `PipelineConfigDrawer`, `BatchRunnerPanel`, `ExportEvalModal`), and `RightTelemetryPane` (arrowless popup buttons for `Judge Verdict` and 2-column `Retrieved Chunks`, inline collapsed-by-default `Latency Waterfall` spoiler, plus `Vector Map` and `Benchmarks` tabs).
  - Public `/results` route (`frontend/src/components/results/ResultsReportPage.tsx`, `ReportHeaderActions.tsx`, `ResultsCharts.tsx`, `charts/*`).
- **Shared UI Primitives (Reuse Rather Than Reinvent):**
  - `frontend/src/components/ui/SectionModal.tsx` (`SectionModal`, `SidepanelSectionButton`)
  - `frontend/src/components/ui/ThemeToggle.tsx`
  - `frontend/src/components/ui/Tooltip.tsx`
  - `frontend/src/components/ui/ConfirmModal.tsx`
  - `frontend/src/components/ui/CopyButton.tsx`
  - `lucide-react` icons
  - `frontend/src/index.css` motion helpers (including `prefers-reduced-motion` support)

---

## 2. Evaluation Pillars

1. **Dual-Theme Token Parity & Layout Integrity**
   - Enforce dual-theme token parity across Charcoal Dark and Paper Light: flag any hardcoded dark-only Tailwind palette utilities (`slate-*`, `cyan-*`, `indigo-*`, `violet-*`, `emerald-*`, `amber-*`, `rose-*`), `prose-invert`, or hardcoded dark SVG hex/rgba colors in charts.
   - Verify crisp text/surface contrast, legible chart axes/gridlines/labels/tooltips, hairline borders, and sentence-case hierarchy matching neighboring `rounded-[20px]` panes.
   - Reuse `frontend/src/components/ui/` primitives (`SectionModal`, `SidepanelSectionButton`, `ThemeToggle`, `Tooltip`, `ConfirmModal`, `CopyButton`) and `lucide-react` icons instead of creating inconsistent ad-hoc variants.
   - Ensure no text clipping, overlapping elements, z-index collisions, or broken scroll containers inside `WorkbenchShell`'s `h-screen overflow-hidden` layout.
   - Verify complete interactive states on touched flows (`loading`, `empty`, `error`, `disabled`, `streaming`) and zero runtime console errors, uncaught `pageerror` events, or unexpected `5xx` responses.

2. **Responsive & HF Spaces Iframe Ergonomics**
   - Verify layout integrity across desktop (`1440x900`), compact/HF Spaces iframe (`1024x768`), and narrow/mobile (`390x844`).
   - Flag horizontal page overflow (`document.documentElement.scrollWidth > window.innerWidth`).
   - Ensure collapsible panes, drawers, and modals remain reachable, scrollable, and dismissible inside `h-screen` without trapping focus/scroll or hiding primary actions.
   - Enforce sandboxed iframe resilience: all `localStorage` / `sessionStorage` reads and writes must be wrapped in `try/catch` and never rely on cookies; keep `script-src 'self'` CSP intact (no inline scripts).

3. **Baseline-First Collapsible Disclosure**
   - Enforce `AGENTS.md` Baseline-First & Opt-In Configurability at the UI layer: default Workbench views must stay calm, uncluttered, and runnable on clean baseline defaults.
   - Keep `ArenaControls` compact in a single row; keep popup-trigger sidepanel sections (`Documents`, `Indexed strategies`, `HITL`, `Document instructions`, `Judge Verdict`, 2-column `Retrieved Chunks`) as arrowless tactile buttons opening `SectionModal` popups, and inline collapsible sections (`Document structure`, `Latency Waterfall`) with chevron arrows so button vs. spoiler affordances remain distinct.
   - Advanced RAG, ingestion, retrieval, prompting, and multimodal controls belong behind explicit opt-in toggles, collapsible sections, or drawers (such as `PipelineConfigDrawer`).
   - Active non-baseline overrides must display clear active-override badges or concise summaries alongside an obvious reset-to-baseline path.

4. **Microcopy & Cognitive Load**
   - Provide concise, accurate labels and helpful `Tooltip` explanations for RAG parameters, strategies, and telemetry metrics.
   - Keep side-by-side Arena comparison telemetry scannable without crowded badges, ALL-CAPS shouty headers, or redundant text.
   - Ensure destructive prompts (`ConfirmModal`) are unambiguous and error messages provide actionable, human-readable recovery guidance.

---

## 3. Severity Calibration & Proportionate Judgment Rule

| Severity | Blocking? | Objective Criteria |
| :--- | :--- | :--- |
| `CRITICAL` | Yes | Unusable or unreachable primary control; modal/drawer trap blocking the workflow; uncaught runtime crash/`pageerror`; invisible or unreadable UI; silently forcing non-baseline RAG controls on in violation of Baseline-First UX. |
| `HIGH` | Yes | Severe layout breakage, clipping, or horizontal overflow at `1440x900` or `1024x768`; missing loading/empty/error state causing a stuck or broken UX; z-index collision hiding controls; unguarded `localStorage`/`sessionStorage` breaking sandboxed iframes; broken interactive state transitions in touched flows. |
| `MEDIUM` | Yes | Clear visual token/spacing mismatch vs neighboring `chunk_me` components; confusing hierarchy or ambiguous labels/tooltips causing real cognitive friction; narrow-viewport (`390x844`) cramping or overflow on touched views; missing active-override indicator for opt-in RAG controls; ad-hoc reimplementation of `Tooltip`, `ConfirmModal`, or `CopyButton`. |
| `LOW` | No (Nit) | Purely subjective aesthetic preferences, minor microcopy phrasing preferences when meaning is already clear, or optional polish outside the diff's scope. |

### Proportionate Judgment Rule
Stay strictly scoped to the branch diff and the UI surfaces it affects. Never raise blocking findings based on subjective visual taste or unrelated pre-existing legacy UI that the diff did not touch. Every `CRITICAL`, `HIGH`, or `MEDIUM` finding must cite concrete `frontend/...:line` code evidence and/or live browser evidence (viewport, DOM/computed measurement, console error, or scratch screenshot path).

---

## 4. Hybrid Live Playwright MCP Inspection Procedure

Run this procedure when the parent provides a live server URL (`http://127.0.0.1:<PORT>`), an ephemeral `demo` auth object (`token`, `sessionId`, `role`), and a scratch screenshot directory path (`<scratchDir>`). If `live_mode` is `STATIC_ONLY (...)`, skip browser calls and complete the full static review.

1. **Hang-Proof Navigation Rule**
   - Never call bare `browser_navigate` (it lacks `timeout` and `waitUntil` options and can hang indefinitely).
   - Always drive Playwright via `browser_run_code_unsafe` using `{ waitUntil: "domcontentloaded", timeout: 15000 }` and bounded explicit timeouts.

2. **Secret-Safe Authentication**
   - Never read `.env` or request `DEMO_PASSCODE`.
   - If `LoginGate` (`frontend/src/components/LoginGate.tsx`) is in scope, inspect `http://127.0.0.1:<PORT>/` unauthenticated first.
   - For Workbench checks, seed `sessionStorage` with the parent-provided ephemeral `demo` auth object (`chunkme_jwt`, `chunkme_session_id`, `chunkme_role`) inside the browser context and reload `/`.
   - For public results checks, navigate directly to `http://127.0.0.1:<PORT>/results`.

3. **Affected-Surface Scoping, Dual Themes & Viewports**
   - Inspect only the routes, panes, drawers, and modals touched by the diff (or both Workbench `/` and `/results` if shared shell, `Header`, or `index.css` changed).
   - Inspect **both** **Charcoal Dark** and **Paper Light** themes via `ThemeToggle` (or `data-theme="dark"` / `data-theme="light"`) to catch contrast regressions, hardcoded dark colors, unreadable SVG chart elements, or `prose-invert` leaks.
   - Test at `1440x900` (desktop), `1024x768` (compact / HF Spaces iframe), and `390x844` (narrow / mobile).
   - Exercise newly added or modified interactive states (drawers, toggles, tabs, tooltips, modals) where safe and non-destructive.
   - Attach `page.on("pageerror", ...)` and `page.on("console", ...)` error collectors, and check for horizontal overflow (`document.documentElement.scrollWidth > window.innerWidth`) plus clipped or obscured interactive controls.

4. **Scratch Screenshots (Read Back Before Reporting)**
   - Save PNG screenshots strictly inside the parent-supplied scratch directory (`<scratchDir>/<surface>-<theme>-<viewport>.png`), never inside the git repository.
   - Inspect every captured screenshot with `read_file` before reporting visual findings.

5. **Graceful Fallback**
   - If Playwright MCP fails to connect, is locked, or throws a transport error, stop browser calls immediately (never retry in a loop), complete the full static frontend code review, and begin your response with:
     `inspection_mode: STATIC_ONLY (Playwright MCP unavailable/locked: <exact error>)`
   - When live inspection completes, begin your response with:
     `inspection_mode: LIVE_PLAYWRIGHT (<checked surfaces & viewports>)`

6. **Mandatory Browser Cleanup**
   - Before returning the review report — on both normal completion and any Playwright error, timeout, or lock fallback — you MUST call `browser_close` (best-effort) so your Playwright browser session closes immediately rather than leaving Chromium open until sibling reviewers finish.
   - If `browser_close` errors after browser usage, note the exact error in the report header so the parent can surface it.

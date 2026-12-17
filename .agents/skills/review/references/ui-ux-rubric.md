# UI/UX Review Rubric (`chunk_me`)

Use this rubric during `ui-ux-reviewer` reviews to evaluate touched `frontend/` changes objectively via static code inspection and, when available, live Playwright MCP inspection against the built SPA.

---

## 1. `chunk_me` Design Language & Surfaces

- **Palette & Typography:** Dark-only theme (`color-scheme: dark` in `frontend/src/index.css`). Surfaces use `bg-slate-950` / `bg-slate-900`, subtle borders (`border-slate-800/90`), and `text-slate-100` / `text-slate-300` / `text-slate-400`. Semantic accents use `cyan`, `indigo`, `amber`, `emerald`, and `rose`. Body typography uses `Inter`, with `font-mono` reserved for numeric, latency, token, and budget readouts.
- **Core Surfaces:**
  - `LoginGate` (`frontend/src/components/LoginGate.tsx`): Passcode entry and session start.
  - 3-pane collapsible `WorkbenchShell` (`frontend/src/components/WorkbenchShell.tsx`): `Header`, `LeftPane` (documents, profiler, strategy form, indexes), `CenterArenaPane` (controls, run cards, `StreamColumn`, `PipelineConfigDrawer`, `BatchRunnerPanel`, `ExportEvalModal`), and `RightTelemetryPane` (`ChunksInspector`, `EvalVerdictCard`, `LatencyBreakdown`, `SessionBenchmarks`).
  - Public `/results` route (`frontend/src/components/results/ResultsReportPage.tsx`, `ResultsCharts.tsx`).
- **Shared UI Primitives (Reuse Rather Than Reinvent):**
  - `frontend/src/components/ui/Tooltip.tsx`
  - `frontend/src/components/ui/ConfirmModal.tsx`
  - `frontend/src/components/ui/CopyButton.tsx`
  - `lucide-react` icons
  - `frontend/src/index.css` motion helpers (including `prefers-reduced-motion` support)

---

## 2. Evaluation Pillars

1. **Visual Consistency & Layout Integrity**
   - Align with `chunk_me` dark slate/cyan/indigo tokens, typography (`Inter` + `font-mono` for metrics), visual hierarchy, and spacing/density of neighboring panes.
   - Reuse `frontend/src/components/ui/` primitives (`Tooltip`, `ConfirmModal`, `CopyButton`) and `lucide-react` icons instead of creating inconsistent ad-hoc variants.
   - Ensure no text clipping, overlapping elements, z-index collisions, or broken scroll containers inside `WorkbenchShell`'s `h-screen overflow-hidden` layout.
   - Verify complete interactive states on touched flows (`loading`, `empty`, `error`, `disabled`, `streaming`) and zero runtime console errors, uncaught `pageerror` events, or unexpected `5xx` responses.

2. **Responsive & HF Spaces Iframe Ergonomics**
   - Verify layout integrity across desktop (`1440x900`), compact/HF Spaces iframe (`1024x768`), and narrow/mobile (`390x844`).
   - Flag horizontal page overflow (`document.documentElement.scrollWidth > window.innerWidth`).
   - Ensure collapsible panes, drawers, and modals remain reachable, scrollable, and dismissible inside `h-screen` without trapping focus/scroll or hiding primary actions.
   - Enforce sandboxed iframe resilience: all `localStorage` / `sessionStorage` reads and writes must be wrapped in `try/catch` and never rely on cookies.

3. **Baseline-First Progressive Disclosure**
   - Enforce `AGENTS.md` Baseline-First & Opt-In Configurability at the UI layer: default Workbench views must stay uncluttered and runnable on clean baseline defaults.
   - Advanced RAG, ingestion, retrieval, prompting, and multimodal controls belong behind explicit opt-in toggles, collapsible sections, or drawers (such as `PipelineConfigDrawer`).
   - Active non-baseline overrides must display clear active-override badges or concise summaries alongside an obvious reset-to-baseline path.

4. **Microcopy & Cognitive Load**
   - Provide concise, accurate labels and helpful `Tooltip` explanations for RAG parameters, strategies, and telemetry metrics.
   - Keep side-by-side Arena comparison telemetry scannable without crowded badges or redundant text.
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

3. **Affected-Surface Scoping & Viewports**
   - Inspect only the routes, panes, drawers, and modals touched by the diff (or both Workbench `/` and `/results` if shared shell, `Header`, or `index.css` changed).
   - Test at `1440x900` (desktop), `1024x768` (compact / HF Spaces iframe), and `390x844` (narrow / mobile).
   - Exercise newly added or modified interactive states (drawers, toggles, tabs, tooltips, modals) where safe and non-destructive.
   - Attach `page.on("pageerror", ...)` and `page.on("console", ...)` error collectors, and check for horizontal overflow (`document.documentElement.scrollWidth > window.innerWidth`) plus clipped or obscured interactive controls.

4. **Scratch Screenshots (Read Back Before Reporting)**
   - Save PNG screenshots strictly inside the parent-supplied scratch directory (`<scratchDir>/<surface>-<viewport>.png`), never inside the git repository.
   - Inspect every captured screenshot with `read_file` before reporting visual findings.

5. **Graceful Fallback**
   - If Playwright MCP fails to connect, is locked, or throws a transport error, stop browser calls immediately (never retry in a loop), complete the full static frontend code review, and begin your response with:
     `inspection_mode: STATIC_ONLY (Playwright MCP unavailable/locked: <exact error>)`
   - When live inspection completes, begin your response with:
     `inspection_mode: LIVE_PLAYWRIGHT (<checked surfaces & viewports>)`

6. **Mandatory Browser Cleanup**
   - Before returning the review report — on both normal completion and any Playwright error, timeout, or lock fallback — you MUST call `browser_close` (best-effort) so your Playwright browser session closes immediately rather than leaving Chromium open until sibling reviewers finish.
   - If `browser_close` errors after browser usage, note the exact error in the report header so the parent can surface it.

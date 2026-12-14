---
name: ship
description: >-
  Ships a reviewed chunk_me feature branch to the Pull Request stage by
  verifying completeness against the plan, running affected tests, full quality
  gates, and a local Playwright E2E smoke suite, updating docs/DEV_LOG.md,
  merging safely into staging, opening a PR to main, and reporting locations
  and remaining action items.
---

# Ship (`chunk_me`)

Brings a completed feature branch (`feat/<id>-<slug>`) to the Pull Request stage with full verification, `docs/DEV_LOG.md` logging, safe `staging` integration, PR creation targeting `main`, and a structured handoff report.

---

## Step 1 — Verify Plan Completeness & Branch Hygiene

1. Confirm the active worktree/branch is a feature branch (never `main` or `staging`):
   ```bash
   git branch --show-current
   git status -sb
   ```
   Ensure there are no unintended untracked/dirty files (and `.env` is never tracked).
2. Read the feature's `docs/features/<id>-<slug>/plan.md` and `spec.md` (or matching `docs/plan/milestone-*.md`).
3. Audit every checklist item and acceptance criterion against the branch diff (`git diff main...HEAD`):
   - If any required item is missing or unchecked without justification, **halt** and report the incomplete items rather than shipping partial work.
   - Note in the report whether the `review` skill already produced a `CLEAN PASS` (if no `review(...)` commit or user confirmation exists, note running `review` as a recommended check or action item).

---

## Step 2 — Run Affected Tests & Full Quality Gates

1. Identify changed files:
   ```bash
   git diff --name-only main...HEAD
   ```
2. Map changed modules (`src/chunk_me/<area>/...`, `frontend/...`, `alembic/...`) to matching tests under `tests/unit/` and `tests/integration/`, and run those **affected tests first**:
   ```bash
   uv run pytest <affected_test_paths> -v
   ```
3. Run the **full** `AGENTS.md` quality and test suite:
   ```bash
   uv run ruff check .
   uv run ruff format --check .
   uv run mypy .
   uv run pytest -v
   cd frontend && npm run build
   ```
4. If any affected test or quality gate fails, **halt** and fix/report before proceeding.

---

## Step 3 — Local E2E Smoke Suite (Playwright MCP)

Follow [references/e2e-smoke.md](./references/e2e-smoke.md):

1. Probe whether local Postgres (`5432`) and Redis (`6379`) (or configured `.env` targets) are reachable.
2. **If Postgres or Redis is unreachable:**
   - Do **not** fail silently or hang. Record Playwright E2E as `SKIPPED (Postgres/Redis not running locally)` and add `"Start Postgres/Redis and re-run local E2E smoke test"` to the Remaining Action Items in Step 7.
3. **If reachable:**
   - Pick a free localhost port in `8010..8099` (never collide with or kill pre-existing user servers on `:8000` or `:5173`).
   - Run `uv run alembic upgrade head`.
   - Launch **one** FastAPI daemon serving the built SPA from `frontend/dist` (`SERVE_STATIC=true STATIC_DIR=frontend/dist FLASHRANK_PREWARM=false uv run uvicorn chunk_me.main:app --host 127.0.0.1 --port <PORT>`, `IsDaemon: true`).
   - Run bounded `curl --max-time 5` HTTP/API pre-flight checks (`/api/v1/health`, `/results`, `/data/results.json`, `/`, plus auth + `/api/v1/documents`) before opening the browser.
   - Run bounded Playwright navigation (`waitUntil: "domcontentloaded"`, `timeout: 15000` via `browser_run_code_unsafe`, avoiding bare `browser_navigate`) for `/results`, passcode login -> Workbench, feature-specific UI checks, and zero console/page errors. If Playwright MCP is locked/unresponsive, record HTTP/API smoke as `PASSED` and browser E2E as `SKIPPED (Playwright MCP unavailable/locked: <error>)` and continue.
   - **Mandatory cleanup:** Always terminate the started FastAPI daemon (`manage_task` `kill`) and call `browser_close` (best-effort) in all paths (pass or fail).

---

## Step 4 — Update `docs/DEV_LOG.md`

Append a structured milestone/feature entry to `docs/DEV_LOG.md` following all 6 required sections in `AGENTS.md`:
1. Architectural decisions and trade-offs
2. File structure and data flow walkthrough
3. Applied Python / AI engineering patterns
4. Exact CLI commands to run tests and verify the feature
5. **Agent's Critical Reflection & Trade-offs**
6. **Future Improvements**

Commit the `docs/DEV_LOG.md` update (and any checked-off `plan.md` items) on `feat/<id>-<slug>`:
```bash
git add docs/DEV_LOG.md
git commit -m "docs(<id>): update DEV_LOG for ship"
```

---

## Step 5 — Merge into `staging` Safely

Never force-push (`--force`) and never disturb a dirty primary checkout.

1. Fetch remote state if `origin` is reachable:
   ```bash
   git fetch origin
   ```
2. Ensure a local `staging` branch exists:
   - If `origin/staging` exists, create/update local `staging` from `origin/staging`.
   - If neither local `staging` nor `origin/staging` exists, create `staging` from `main`:
     ```bash
     git branch staging main
     ```
3. Perform the merge inside a temporary sibling worktree so the primary checkout stays untouched:
   ```bash
   git worktree add ../chunk_me-worktrees/_staging-merge staging
   ```
   Inside `../chunk_me-worktrees/_staging-merge`:
   ```bash
   git merge --no-ff "feat/<id>-<slug>" -m "chore(staging): merge feat/<id>-<slug>"
   ```
4. Handle result:
   - **On clean merge:** push `staging` (`git push -u origin staging`), then remove the temporary worktree (`git worktree remove ../chunk_me-worktrees/_staging-merge`).
   - **On merge conflict:** immediately run `git merge --abort`, remove `../chunk_me-worktrees/_staging-merge`, do **not** push `staging`, record the conflicting files as a high-priority Remaining Action Item, and continue to Step 6.

---

## Step 6 — Push Feature Branch & Open PR -> `main`

1. Push the feature branch (never force-push):
   ```bash
   git push -u origin "feat/<id>-<slug>"
   ```
2. Open the Pull Request targeting `main`:
   - **Preferred (`gh` CLI):**
     ```bash
     gh pr create --base main --head "feat/<id>-<slug>" \
       --title "<concise PR title>" \
       --body "<summary, spec/plan links, verification results, staging status>"
     ```
   - **Fallback 1 (GitHub REST API via `GITHUB_TOKEN`):**
     If `gh` is missing or unauthenticated and `GITHUB_TOKEN` is set, create the PR via `POST https://api.github.com/repos/sizzlorr/chunk-me/pulls` (`base: "main"`, `head: "feat/<id>-<slug>"`).
   - **Fallback 2 (Manual Action Item):**
     If neither `gh` nor `GITHUB_TOKEN` is available, do not fail the ship report — generate the exact PR title, PR body, and GitHub compare URL (`https://github.com/sizzlorr/chunk-me/compare/main...feat/<id>-<slug>?expand=1`) and list opening the PR as a Remaining Action Item.

---

## Step 7 — Final Ship Report

Output a concise, factual report with three sections:

1. **Where Everything Lives**
   - PR URL (or compare URL + ready-to-paste title/body)
   - Feature branch (`feat/<id>-<slug>`) & worktree path (`../chunk_me-worktrees/<id>-<slug>`)
   - `staging` merge status (`merged & pushed`, `conflict aborted`, etc.)
   - Spec, plan, and dev log links (`spec.md`, `plan.md`, `docs/DEV_LOG.md`)
   - Summary of modified/added files
2. **Verification Results**
   - Affected tests (`uv run pytest <paths> -v`)
   - Full gates (`ruff check`, `ruff format --check`, `mypy`, `pytest`, `npm run build`)
   - Local Playwright E2E smoke result (`PASSED` with checked routes, or `SKIPPED` with exact reason)
3. **Remaining Action Items for You**
   - Review and merge PR into `main` (if opened) or open PR via compare URL (if `gh` unavailable)
   - Any skipped E2E / `staging` conflict / `gh auth` setup steps
   - Any Alembic migrations (`alembic upgrade head`) or production env var updates needed before deploying
   - Post-merge worktree cleanup command:
     ```bash
     git worktree remove ../chunk_me-worktrees/<id>-<slug>
     ```

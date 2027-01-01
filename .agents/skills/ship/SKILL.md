---
name: ship
description: >-
  Invoke only when explicitly requested by the user. Ships a reviewed chunk_me
  feature branch to the Pull Request stage by verifying completeness against the
  plan, running affected tests, full quality gates, and a local Playwright E2E
  smoke suite, running docs-sync for living docs, updating docs/DEV_LOG.md,
  merging safely into staging, opening a PR to main, and reporting locations
  and remaining action items.
---

# Ship (`chunk_me`)

Brings a completed feature branch (`feat/<id>-<slug>`) to the Pull Request stage with full verification, `docs/DEV_LOG.md` logging, safe `staging` integration, PR creation targeting `main`, and a structured handoff report.

---

## Step 1 — Verify Plan Completeness & Branch Hygiene

1. Confirm the active branch is a feature branch (never `main` or `staging`):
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
   uv run pytest -q --tb=short
   cd frontend && npm run lint:boundaries && npm run build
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
   - **Mandatory cleanup:** Follow `references/e2e-smoke.md` Section 5 in all paths (pass, pre-flight fail, Playwright lock/error, or abort): call `browser_close` (logging any failure if Playwright was opened), kill the FastAPI daemon via `manage_task`, verify `<PORT>` is unbound via `lsof -nP -iTCP:<PORT> -sTCP:LISTEN` (terminating only a verified orphaned `chunk_me.main:app` child PID on `--port <PORT>`), and verify zero lingering daemon tasks via `manage_task` (`Action: "list"`).

---

## Step 4 — Sync Living Docs (`docs-sync`) & Update `docs/DEV_LOG.md` / `docs/PLAN.md`

1. Run the [docs-sync](../docs-sync/SKILL.md) workflow scoped strictly to the feature branch diff (`git diff --name-only main...HEAD`), updating any drifted living docs (`README.md`, `docs/SPEC.md`, `docs/RAG_CONFIG_SPEC.md`, `docs/DEPLOYMENT.md`, `GLOSSARY.md`, or `docs/ENGINEERING_CHALLENGES.md` when a major post-mortem applies) and recording `NO_DOC_DRIFT` for unaffected docs.
2. Append a structured milestone/feature entry to `docs/DEV_LOG.md` following all 6 required sections:
   1. Architectural decisions and trade-offs
   2. File structure and data flow walkthrough
   3. Applied Python / AI engineering patterns
   4. Exact CLI commands to run tests and verify the feature
   5. **Agent's Critical Reflection & Trade-offs**
   6. **Future Improvements**
3. When shipping a local milestone (`feat/m<NN>-...`), update that milestone's status row in `docs/PLAN.md` from `Planned` to `Done`.
4. Commit the `docs/DEV_LOG.md` update, `docs/PLAN.md` status update (when applicable), any living docs updated by `docs-sync`, and any checked-off `plan.md` items on `feat/<id>-<slug>` (never `.env` or stray files):
   ```bash
   git add docs/DEV_LOG.md docs/PLAN.md <updated_living_docs>
   git commit -m "docs(<id>): sync docs and update DEV_LOG for ship"
   ```

---

## Step 5 — Merge into `staging` Safely

Never force-push (`--force`) and never switch branches with a dirty working tree.

1. Confirm the working tree is clean (`git status --porcelain` is empty; Step 4 just committed `docs/DEV_LOG.md`).
2. Fetch remote state if `origin` is reachable:
   ```bash
   git fetch origin
   ```
3. Check out `staging`:
   - If local `staging` exists:
     ```bash
     git checkout staging
     ```
     (and fast-forward from `origin/staging` if reachable: `git merge --ff-only origin/staging`).
   - Else if `origin/staging` exists:
     ```bash
     git checkout -b staging origin/staging
     ```
   - Else:
     ```bash
     git checkout -b staging main
     ```
4. Merge the feature branch into `staging`:
   ```bash
   git merge --no-ff "feat/<id>-<slug>" -m "chore(staging): merge feat/<id>-<slug>"
   ```
5. Handle result:
   - **On clean merge:** push `staging` (`git push -u origin staging`), then switch back to the feature branch (`git checkout "feat/<id>-<slug>"`).
   - **On merge conflict:** immediately run `git merge --abort`, switch back (`git checkout "feat/<id>-<slug>"`), do **not** push `staging`, record the conflicting files as a high-priority Remaining Action Item, and continue to Step 6.

---

## Step 6 — Push Feature Branch & Open PR -> `main`

1. Push the feature branch (never force-push):
   ```bash
   git push -u origin "feat/<id>-<slug>"
   ```
2. Open the Pull Request targeting `main` using this concise, scannable PR body template (use canonical terms from [GLOSSARY.md](../../../GLOSSARY.md)):

   ```markdown
   ## Summary
   <compact visual: diff-tree, call-tree, component-tree, or Mermaid flow>

   ## Evidence
   - **Before:** <failing test / previous behavior / screenshot>
   - **After:** <passing test output / Playwright screenshot / gate summary>

   ## Merge Danger
   **Door:** <one-way | two-way>
   <call out Alembic migrations, config_hash changes, or auth/isolation changes as one-way doors>

   **Blast Radius:** <one-word or short scope>
   <staging merge status, spec/plan links, and follow-up actions if any>
   ```

   - **Preferred (`gh` CLI):**
     ```bash
     gh pr create --base main --head "feat/<id>-<slug>" \
       --title "<concise PR title>" \
       --body "<formatted Summary / Evidence / Merge Danger body>"
     ```
   - **Fallback 1 (GitHub REST API via `GITHUB_TOKEN`):**
     If `gh` is missing or unauthenticated and `GITHUB_TOKEN` is set, create the PR via `POST https://api.github.com/repos/sizzlorr/chunk-me/pulls` (`base: "main"`, `head: "feat/<id>-<slug>"`).
   - **Fallback 2 (Manual Action Item):**
     If neither `gh` nor `GITHUB_TOKEN` is available, do not fail the ship report — generate the exact PR title, PR body, and GitHub compare URL (`https://github.com/sizzlorr/chunk-me/compare/main...feat/<id>-<slug>?expand=1`) and list opening the PR as a Remaining Action Item.

---

## Step 7 — Final Ship Report

Before outputting the final report, run `manage_task` (`Action: "list"`) to confirm no lingering E2E daemon task remains running; include any `browser_close` failure or unreleased `<PORT>` under **Remaining Action Items for You** if teardown hit a block.

**Record Ship Metrics:** Append the ship snapshot (including automatic scope-drift calculation against `plan.md`) to git-ignored `.agent-metrics/runs.jsonl`:
```bash
uv run python scripts/agent_metrics.py record-ship \
  --feature-id "<id>" --branch "<branch>" \
  --auto-scope-drift-from-plan "docs/features/<id>-<slug>/plan.md"
```

Output a concise, factual report with three sections:

1. **Where Everything Lives**
   - PR URL (or compare URL + ready-to-paste title/body)
   - Feature branch (`feat/<id>-<slug>`)
   - `staging` merge status (`merged & pushed`, `conflict aborted`, etc.)
   - Spec, plan, and dev log links (`spec.md`, `plan.md`, `docs/DEV_LOG.md`)
   - **Docs Sync:** updated living docs (with links) or `NO_DOC_DRIFT`
   - Summary of modified/added files
2. **Verification Results**
   - Affected tests (`uv run pytest <paths> -v`)
   - Full gates (`ruff check`, `ruff format --check`, `mypy`, `pytest`, `npm run lint:boundaries`, `npm run build`)
   - Local Playwright E2E smoke result (`PASSED` with checked routes, or `SKIPPED` with exact reason)
3. **Remaining Action Items for You**
   - Review and merge PR into `main` (if opened) or open PR via compare URL (if `gh` unavailable)
   - Any skipped E2E / `staging` conflict / `gh auth` setup steps
   - Any Alembic migrations (`alembic upgrade head`) or production env var updates needed before deploying
   - Post-merge branch cleanup command:
     ```bash
     git checkout main && git pull --ff-only && git branch -d "feat/<id>-<slug>"
     ```

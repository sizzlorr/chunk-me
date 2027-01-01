---
name: review
description: >-
  Invoke only when explicitly requested by the user. Runs simultaneous
  integrated code and spec review alongside a SOLID architecture critic and a
  conditional hybrid UI/UX reviewer (when frontend files change), confirms real
  findings, applies fixes, and iterates through up to three review rounds
  until a clean pass.
---

# Review (`chunk_me`)

Adversarial multi-agent review workflow for `chunk_me`. Runs a Spec & Code Reviewer, an Architecture Critic, and (when `frontend/**` changes or explicitly requested) a hybrid UI/UX Reviewer simultaneously in read-only isolation, triages findings, fixes confirmed blocking issues, re-runs quality gates, and loops up to 3 rounds until clean.

---

## Step 1 — Gather Review Context

1. Confirm you are on the target feature branch (not `main`, unless reviewing uncommitted changes intentionally).
2. **Fail-fast ref & non-empty diff check** (run before spawning any subagent):
   ```bash
   git rev-parse --verify main
   git status -sb
   git diff --stat --merge-base main
   git ls-files --others --exclude-standard
   ```
   - If `main` cannot be resolved, or **both** `git diff --merge-base main` and `git ls-files --others --exclude-standard` are empty, **halt immediately** and report why instead of spawning empty reviewer runs.
   - Include any uncommitted changes (`git diff` / `git diff --cached` / untracked files) in the review scope when present.
3. Locate the active feature spec and plan:
   - Check `docs/features/*/spec.md` and `docs/features/*/plan.md` added on this branch (or the relevant `docs/plan/milestone-*.md` if working from a milestone).
4. Detect whether frontend changes are in scope:
   ```bash
   git diff --name-only main...HEAD
   git status --porcelain
   ```
   - Set `has_frontend_changes = true` if any changed, staged, or untracked file is under `frontend/` **or** the user explicitly requested a UI/UX review.
   - Otherwise set `has_frontend_changes = false` and record `ui-ux-reviewer` as `SKIPPED (no frontend changes)`.
5. Read [AGENTS.md](../../../AGENTS.md) so both review criteria and fixes respect all project guardrails.

---

## Step 2 — Define & Launch Read-Only Reviewers (Parallel)

Define the read-only subagent types via `define_subagent` (all with `EnableWriteTools: false` and `EnableSubagentTools: false`):

1. **`spec-code-reviewer`** (`EnableMCPTools: false`)
   - **Focus:** Functional correctness, **Spec Fidelity** (`spec.md` / `plan.md` completeness, missing or partial requirements, unrequested behavior), edge cases, bug hunting, semantic test quality (referencing `AGENTS.md`, `.agents/rules/`, `GLOSSARY.md`, and `docs/OUT_OF_SCOPE.md` rather than restating them here), and **semantic Anti-Cheat auditing** (unauthorized edits to existing tests, weakened assertions like `toBeTruthy`/`toBeDefined` replacing strict equality, hardcoded/stubbed outputs, edits outside `plan.md`'s declared `target_files`, and unrequested refactoring). Tag any tampering or bypass finding with category `ANTI_CHEAT` (zero-retry replacement trigger).
   - Return findings grouped separately under **`Spec Fidelity`** and **`Code & Test Quality`** so neither masks the other.
2. **`architecture-critic`** (`EnableMCPTools: false`)
   - **Focus:** Strict SOLID principles (SRP, OCP, LSP, ISP, DIP) and `chunk_me` architectural layering (`api/v1` -> `services`/`agents` -> `db`/`schemas`/`core`, plus `observability`), checking [references/critic-rubric.md](./references/critic-rubric.md).
3. **`ui-ux-reviewer`** (`EnableMCPTools: true`, defined and launched **only when active for this round**)
   - **Focus:** Visual consistency & layout integrity, responsive & HF Spaces iframe ergonomics (`1440x900`, `1024x768`, `390x844`), baseline-first progressive disclosure, and microcopy/cognitive load, checking [references/ui-ux-rubric.md](./references/ui-ux-rubric.md) via static frontend review plus live Playwright MCP inspection when available.

### Parent-Owned Live Preview Setup (Only When `ui-ux-reviewer` Runs This Round)

Before launching `ui-ux-reviewer`, set up an isolated built-SPA preview using the same safety rules as [../ship/references/e2e-smoke.md](../ship/references/e2e-smoke.md):

1. Probe local Postgres and Redis TCP connectivity (resolved via `get_settings()`). If either is unreachable, skip daemon startup and pass `live_mode: STATIC_ONLY (Postgres/Redis not running locally)` to `ui-ux-reviewer`.
2. If reachable:
   - Check `manage_task` (`Action: "list"`) to ensure no FastAPI preview daemon from a prior round is still running; if one exists, run **Mandatory Per-Round Teardown** and verify its port is free before proceeding.
   - Run `cd frontend && npm run build` (skip a redundant rebuild in Round `N + 1` if Step 4 just built `frontend/dist` with no subsequent edits).
   - Pick an unbound localhost port in `8010..8099` (never touch `:8000` or `:5173`), logging any occupied ports skipped so leaked servers are surfaced rather than silently bypassed.
   - Start **one** isolated FastAPI daemon serving the built SPA (`SERVE_STATIC=true STATIC_DIR=frontend/dist FLASHRANK_PREWARM=false uv run uvicorn chunk_me.main:app --host 127.0.0.1 --port <PORT>`, `IsDaemon: true`, `WaitMsBeforeAsync: 1000`).
   - Run bounded `curl --max-time 5 -fsS` pre-flight checks on `/api/v1/health`, `/`, and `/results`, and mint one ephemeral localhost `demo` session via `get_settings()` without touching `.env` with shell text tools or printing the passcode:
     ```bash
     uv run python -c "
     import json, urllib.request
     from chunk_me.core.config import get_settings
     passcode = get_settings().demo_passcode.get_secret_value()
     req = urllib.request.Request(
         'http://127.0.0.1:<PORT>/api/v1/auth/login',
         data=json.dumps({'passcode': passcode}).encode(),
         headers={'Content-Type': 'application/json'},
     )
     with urllib.request.urlopen(req, timeout=5) as resp:
         body = json.loads(resp.read())
     print(json.dumps({'status': resp.status, 'role': body.get('role'), 'session_id': body.get('session_id'), 'token_len': len(body.get('access_token', ''))}))
     "
     ```
     (Pass the minted `access_token`, `session_id`, and `role` in-memory to `ui-ux-reviewer` without printing the passcode or writing secrets to disk.)
   - If pre-flight or login fails, run **Mandatory Per-Round Teardown** in full (including `<PORT>` release verification and orphaned `chunk_me.main:app` child PID cleanup per [../ship/references/e2e-smoke.md](../ship/references/e2e-smoke.md#5-mandatory-teardown)) and pass `live_mode: STATIC_ONLY (local server pre-flight failed: <reason>)` to `ui-ux-reviewer`.
3. Create a per-round scratch directory outside the git repository (`<appDataDir>/brain/<conversation-id>/scratch/ui-review-r<N>/`) for any Playwright screenshots.

### Parallel Invocation

In **each round** (`round = 1..3`), launch **fresh** instances of all active reviewers **simultaneously** in the same turn using parallel `invoke_subagent` calls (2 reviewers on backend/docs-only diffs; 3 reviewers when `ui-ux-reviewer` is active). Every reviewer dispatch **must start in a fresh context window** (never fork the parent conversation) so prior anchoring never leaks into the review.

Provide each subagent with:
- The repository root path and branch name
- Exact diff commands/files (`git diff main...HEAD`, plus any uncommitted files)
- Paths to `spec.md`, `plan.md`, `AGENTS.md`, plus `.agents/skills/review/references/critic-rubric.md` (for `architecture-critic`) and `.agents/skills/review/references/ui-ux-rubric.md` (for `ui-ux-reviewer`)
- For `ui-ux-reviewer`: the list of changed `frontend/` files, `live_mode`, and (when live) `http://127.0.0.1:<PORT>`, the ephemeral `demo` auth payload (`token`, `sessionId`, `role`), and the per-round scratch screenshot directory
- Required output schema per finding:
  - `severity`: `CRITICAL | HIGH | MEDIUM | LOW`
  - `category`: (e.g., `SPEC_GAP`, `BUG`, `SECURITY`, `ANTI_CHEAT`, `ASYNC`, `SOLID_SRP`, `SOLID_DIP`, `LAYERING`, `TEST_GAP`, `UI_LAYOUT`, `UI_CONSISTENCY`, `UI_RESPONSIVE`, `UI_DISCLOSURE`, `UI_COPY`, `UI_STATE`)
  - `location`: `relative/path.py:line` or `frontend/src/...:line`
  - `evidence`: concise factual description of what the code/UI does (including viewport, DOM check, or scratch screenshot path for live UI findings) and why it violates the spec, invariant, SOLID/layering rule, or UI/UX rubric
  - `recommended_fix`: concrete minimal change
- **Anti-Bureaucracy Rule (Mandatory for All Reviewers):** Evaluate strictly requirements, `git diff`, and deterministic check outputs — never worker chat history. Skip mechanical checks already enforced by tooling/hooks (`ruff`, `mypy`, `pre_edit_guard.py`, `tests/unit/test_layer_boundaries.py`, `npm run lint:boundaries`), and avoid raising blocking findings over subjective style preferences absent from `AGENTS.md`, `.agents/rules/`, `spec.md`, or `plan.md`.

Stop calling tools and wait for all active subagent messages to arrive (never poll).

### Mandatory Per-Round Teardown

Always execute teardown across **all** round exit paths (normal subagent completion, subagent failure/timeout, early exit, or user interruption) — and always **before** applying edits, running Step 4 quality gates, or exiting the review:

1. If exiting due to a stalled/failed subagent or abort, run `manage_subagents` (`Action: "list"`) and terminate any stalled reviewer subagents (`Action: "kill"`).
2. Call `browser_close` (best-effort safety net in case `ui-ux-reviewer` could not close its browser; if live Playwright ran and `browser_close` fails, record the warning for Step 5 rather than silently ignoring it).
3. If an isolated FastAPI daemon was started for the round:
   - Call `manage_task` (`Action: "kill"`) on the FastAPI daemon task ID.
   - Follow [../ship/references/e2e-smoke.md](../ship/references/e2e-smoke.md#5-mandatory-teardown) to verify `<PORT>` is unbound (`lsof -nP -iTCP:<PORT> -sTCP:LISTEN`), terminate any surviving `chunk_me.main:app` child PID verified via `ps -o pid=,command= -p <PID>` on `--port <PORT>` (never touching `:8000`, `:5173`, or unrelated processes), and re-verify `<PORT>` is free.
4. Run `manage_task` (`Action: "list"`) to confirm zero preview daemons remain before proceeding.

---

## Step 3 — Triage & Confirm Findings

Once all active reviewers (`spec-code-reviewer`, `architecture-critic`, and `ui-ux-reviewer` when active) report back:

1. Deduplicate overlapping findings **within each review axis** (`Spec Fidelity`, `Code & Architecture Standards`, and `UI/UX` when active) — keep the axes separate so a clean Standards pass never masks a Spec failure (or vice versa).
2. **Verify every finding directly** by reading the cited files/lines yourself (and inspecting any cited scratch screenshots via `read_file` for live UI/UX findings):
   - Mark as **CONFIRMED** only if the issue actually exists in the current code/rendered UI and is a real defect, spec gap, security/isolation flaw, material SOLID/layering violation, or objective UI/UX rubric violation.
   - Mark as **DISMISSED** if it is a false positive, misread symbol, over-engineered abstraction that would violate `AGENTS.md` simplicity, purely subjective aesthetic preference, or out-of-scope legacy UI. Record a 1-line rationale for each dismissed item.
3. Classify by blocking threshold:
   - **Blocking:** `CRITICAL`, `HIGH`, `MEDIUM`
   - **Non-blocking:** `LOW` / Nits (record in the final report without blocking or looping)
4. **Tech Lead Appeals (Max 2):** If disputing an Overseer finding, cite the exact satisfied/violated clause of `spec.md`, `plan.md`, `AGENTS.md`, or `.agents/rules/`. Limit disputes to at most **2 appeals** per finding; persistent deadlocks escalate to the human owner.

---

## Step 4 — Fix, Re-verify, and Loop (Max 3 Rounds)

- **If zero confirmed blocking (`CRITICAL`/`HIGH`/`MEDIUM`) issues remain:**
  - Declare **CLEAN PASS** and proceed to Step 5.
- **If 1+ confirmed blocking issues remain:**
  - If `round == 3`: **STOP**, run a **Root-Cause Audit** classifying each unresolved blocker as `worker_fault` (implementation/cheating defect) vs. `spec_fault` (ambiguous/flawed `spec.md` or `plan.md`), and escalate to the user with the structured unresolved-issues report, root-cause classification, and concrete options to resolve or waive. Do not loop past 3 rounds. (Also trigger this Root-Cause Audit after a 3rd failed Worker attempt on any single delegated task.)
  - Otherwise (`round < 3`):
    1. Apply minimal, targeted fixes for all confirmed blocking issues, preserving existing docstrings/comments and avoiding speculative refactors.
    2. Re-verify the touched stack(s) in intermediate rounds (`round < 3`) — Python gates when Python/SQL/Alembic/config changed, frontend gates when `frontend/` changed — and run **all** `AGENTS.md` quality gates in the repository root once before finalizing `CLEAN PASS` / `ship`:
       ```bash
       uv run ruff check .
       uv run ruff format --check .
       uv run mypy .
       uv run pytest
       cd frontend && npm run lint:boundaries && npm run build
       ```
    3. Commit the round's fixes on the feature branch:
       ```bash
       git add -A
       git commit -m "review(round-<N>): address confirmed review and critic findings"
       ```
    4. **Round `N + 1` Activation Check for `ui-ux-reviewer`:**
       - Always launch fresh `spec-code-reviewer` and `architecture-critic` in Round `N + 1`.
       - Re-launch fresh `ui-ux-reviewer` (with fresh Step 2 live preview setup if available) in Round `N + 1` **only if** Round `N` had 1+ UI/UX findings **OR** the Round `N` fix commit touched any file under `frontend/`.
       - Otherwise, skip `ui-ux-reviewer` in Round `N + 1` and record its status as `CARRIED_FORWARD (CLEAN PASS from Round <prev>; no frontend changes in Round <N> fixes)`.
    5. Start Round `N + 1` at Step 2 with fresh active subagent instances reviewing the updated `git diff main...HEAD`.

---

## Step 5 — Final Review Report

**Pre-Report Cleanup Audit:** Right before presenting the summary, run `manage_task` (`Action: "list"`) and `manage_subagents` (`Action: "list"`) to confirm no background preview daemons, bound preview ports, or active reviewer subagents remain. If any teardown or `browser_close` warning occurred, explicitly include it in the report.

**Record Governance Metrics:** Before printing the summary, append the review outcome to git-ignored `.agent-metrics/runs.jsonl`:
```bash
uv run python scripts/agent_metrics.py record-review \
  --feature-id "<id>" --branch "<branch>" \
  --verdict "<CLEAN_PASS|ESCALATED>" --rounds <N> \
  --reviewer "spec-code-reviewer:<raised>:<confirmed>:<dismissed>" \
  --reviewer "architecture-critic:<raised>:<confirmed>:<dismissed>" \
  --reviewer "ui-ux-reviewer:<raised>:<confirmed>:<dismissed>" \
  --category "<CAT>:<count>" --severity "<SEV>:<count>" \
  --worker-replacements <count> --tampering-events <count> \
  --worker-faults <count> --spec-faults <count> \
  --auto-scope-drift-from-plan "docs/features/<id>-<slug>/plan.md"
```
(Omit reviewers, categories, or severities with zero counts.)

Present a concise, factual summary keeping review axes **explicitly unmerged** (do not rerank across axes):
1. **Verdict:** `CLEAN PASS` (or `ESCALATED AFTER 3 ROUNDS`)
2. **Axis Results (Unmerged):**
   - **Spec Fidelity:** status, count, and worst finding (if any)
   - **Code & Architecture Standards:** status, count, and worst finding (if any)
   - **UI/UX Review Status (Per Round):** `LIVE_PLAYWRIGHT (<surfaces/viewports>)`, `STATIC_ONLY (<reason>)`, `CARRIED_FORWARD`, or `SKIPPED (no frontend changes)`, plus count and worst finding (if any)
3. **Round-by-Round Tally:** findings raised, confirmed, dismissed, and fixed per round (by axis)
4. **Confirmed Fixes Applied:** bullet list with `file:line` links
5. **Non-Blocking Nits (`LOW`):** optional polish items and Fowler smell observations logged for awareness
6. **Post-Fix Verification:** exact commands run after the final edit and observed pass/fail counts
7. **Next Step:** ready for the `ship` skill when `CLEAN PASS`.

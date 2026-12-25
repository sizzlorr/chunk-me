← [Master Plan](../PLAN.md) · [Prev: M21](milestone-21-frontend-tests-proxy-observability.md) · [Next: M23](milestone-23-notebooklm-ui-redesign.md)

# Milestone 22: Hybrid Agent Governance Rebuild & Empirical Process Metrics

### Goal & Scope
Rebuild `.agents/` governance into a lean, evidence-driven **2.5-tier model** tailored to `chunk_me` and pair it with passive, git-ignored telemetry so protocol changes are evaluated on empirical outcomes rather than guesswork:

1. **Hybrid 2.5-Tier Governance Model:**
   - **Human Owner = Executive** (sets goals, hard constraints, and final merges to `main`).
   - **Main Coordinator = Tech Lead** (plans atomic tasks, locks contracts, owns integration on `feat/<id>-<slug>`, never hands blind merge conflicts to isolated workers).
   - **Specialized Subagents = Stateless Workers** (narrow `target_files`, isolated locally via Antigravity `Workspace: "share"` when running in parallel).
   - **Upgraded `review` Skill = Independent Overseer** (fresh diff-only read-only reviewers enforcing semantic anti-cheat, anti-bureaucracy, and root-cause audits).
   - Avoids 4-tier org bloat and remote `story/*` / `task/*` branch proliferation.
2. **Deterministic Enforcement (Zero-Token Hooks):** Move syntactic anti-cheat, secret-access, and destructive-command bans out of LLM prompts into `.agents/hooks/` `PreToolUse` guards so violations are blocked reliably at zero token cost.
3. **Empirical Process Metrics & Gap Diagnostics:** Add passive, append-only local telemetry under git-ignored `.agent-metrics/` (`events.jsonl` + `runs.jsonl`) and an offline CLI (`scripts/agent_metrics.py`) supporting retrospective `baseline`, structured recording, `summary`, and `gaps` diagnostics for Statistical Process Control (SPC) tuning.

Zero database schema changes, zero production Docker runtime bloat, zero new Python or frontend dependencies, and `src/chunk_me/` + `frontend/` production code and Baseline-First RAG invariants remain untouched.

### Dependencies & Guardrails
- **Zero new dependencies:** Hook scripts under `.agents/hooks/` remain Python 3.12 stdlib-only (fast execution under system `python3` without requiring `.venv` activation). `scripts/agent_metrics.py` uses stdlib plus existing `pydantic`.
- **Git-ignored telemetry:** Add `.agent-metrics/` to `.gitignore` so high-frequency hook telemetry (`events.jsonl`) and local milestone logs (`runs.jsonl`) never pollute feature PRs or cause merge conflicts.
- **Fail-open telemetry & secret redaction:** Hook telemetry writes must catch all I/O and OS errors and fail open (never blocking tool execution due to a metrics failure) and redact any secret values, tokens, or passcodes before persisting.
- **`AGENTS.md` size budget:** Keep `AGENTS.md` strictly `< 3000` bytes (enforced by `tests/unit/test_agent_hooks.py`).
- **Existing branch model preserved:** Keep `feat/<id>-<slug>` -> `staging` -> PR to `main` (`start-issue` / `ship`); use Antigravity `Workspace: "share"` for local parallel worker isolation instead of `story/*` or remote `task/*` branches.
- **False-positive safety in hooks:** Allow `.env.example` / `.env.prod.example`, comment-only lines, and test fixtures inside `tests/unit/test_agent_hooks.py` (or explicit opt-in markers where justified) so legitimate work is never deadlocked.

### File Tree
```text
chunk_me/
├── .gitignore                                        # Ignore .agent-metrics/
├── .agents/
│   ├── hooks.json                                    # Wire chunkme-command-metrics (PostToolUse on run_command)
│   ├── hooks/
│   │   ├── _common.py                                # Shared stdlib shell/path helpers & FORBIDDEN_PACKAGES
│   │   ├── _metrics.py                               # Stdlib-only JSONL emitter (emit_event), branch/version tags, redaction, fail-open
│   │   ├── pre_edit_guard.py                         # Add .env/.env.prod edit guard, syntactic anti-cheat guards & hook_deny emission
│   │   ├── pre_command_guard.py                      # Add secret-file read guard, destructive git/DB guard & hook_deny emission
│   │   ├── stop_ruff_check.py                        # Emit stop_lint_fail metric event when returning decision: "continue"
│   │   └── post_command_metrics.py                   # Passive PostToolUse observer emitting gate_run (ruff, mypy, pytest, build, test)
│   └── skills/
│       ├── start-issue/SKILL.md                      # Worker roster, atomic task contract, budget caps, model routing & legacy handoff
│       ├── review/
│       │   ├── SKILL.md                              # Overseer anti-cheat, anti-bureaucracy, 3rd-failure audit, appeals & record-review
│       │   └── references/critic-rubric.md           # Explicit Anti-Bureaucracy rule barring subjective style rejections
│       └── ship/SKILL.md                             # Step 7 agent_metrics.py record-ship invocation
├── scripts/
│   ├── agent_metrics.py                              # Offline CLI: baseline | record-review | record-ship | summary | gaps
│   └── agent_metrics_core.py                         # Core Pydantic models, JSONL I/O, git-baseline mining, KPI rollups & SPC diagnostics
└── tests/
    └── unit/
        ├── test_agent_hooks.py                       # Expand tests for new guards, _metrics.py redaction/fail-open & post_command_metrics.py
        └── test_agent_metrics.py                     # Tests for Pydantic schemas, git baseline mining, KPI rollups, drift & gaps diagnostics
```

### Core Components & Contracts

1. **Deterministic Guardrails & Hook Telemetry (`.agents/hooks/*`):**
   - **Shared Emitter (`.agents/hooks/_metrics.py`):** Stdlib-only helper exposing `emit_event(...)` that writes one JSON line to `.agent-metrics/events.jsonl` with:
     ```json
     {
       "ts": "2026-12-24T16:00:00Z",
       "branch": "feat/m22-agent-governance-metrics",
       "protocol_version": "v1-hybrid",
       "event_type": "hook_deny | gate_run | stop_lint_fail",
       "hook": "pre_edit_guard",
       "rule_id": "anti_cheat_skip",
       "tool": "pytest",
       "passed": true,
       "exit_code": 0,
       "target": "relative/path.py"
     }
     ```
     (`rule_id`, `tool`, `passed`, `exit_code`, and `target` are optional per `event_type`.) Swallows all `OSError`/`ValueError` failures so hooks fail open and redacts secret values/tokens/passcodes prior to write.
   - **`pre_edit_guard.py` `rule_id` inventory:**
     - Existing rules: `os_environ`, `event_source`, `mypy_weaken`, `forbidden_dep`.
     - New rules: `secret_file_edit` (`.env`, `.env.prod`, excluding `.env.example` / `.env.prod.example`), `anti_cheat_skip` (`@pytest.mark.skip`, `.skip(`, `.only(`), `anti_cheat_ts_suppress` (`@ts-ignore`, `@ts-nocheck`), `anti_cheat_eslint_disable` (`eslint-disable`), `anti_cheat_as_any` (`as any`), `anti_cheat_empty_except` (bare `except:\s*pass`), and `anti_cheat_noqa` (unapproved `# noqa`).
     - Scope safeguards skip comment-only lines, `.env.example` / `.env.prod.example`, and test fixtures inside `tests/unit/test_agent_hooks.py`.
   - **`pre_command_guard.py` `rule_id` inventory:**
     - Existing rules: `pip_forbidden`, `forbidden_dep`, `deepeval_non_dev`.
     - New rules: `secret_file_read` (reading `.env` / `.env.prod`, excluding `.example`), `destructive_git` (`git push --force` / `-f`, `git reset --hard`), `direct_push_main`, and `destructive_sql` (`DROP DATABASE`, `DROP TABLE`).
   - **`stop_ruff_check.py`:** Emits `stop_lint_fail` whenever it returns `{"decision": "continue", ...}`.
   - Every `deny` decision emits `hook_deny` with its exact `rule_id` and sanitized `target`.

2. **Passive Gate Observer (`.agents/hooks/post_command_metrics.py`):**
   - Registered under `chunkme-command-metrics` in `.agents/hooks.json` as a `PostToolUse` hook matching `run_command`.
   - Inspects executed commands and tool output/error fields for `ruff`, `mypy`, `pytest`, `npm run build`, and `npm test`.
   - Emits `gate_run` (`tool`, `passed`, `exit_code`) without altering command behavior, adding agent turns, or ever failing the tool call.

3. **Hybrid 2.5-Tier Governance Protocol (`start-issue`, `review`, `ship`):**
   - **Roles & Authority:**
     - **Executive (Human Owner):** Defines objectives, hard constraints, and owns merges into `main`.
     - **Tech Lead (Main Coordinator):** Breaks goals into atomic tasks on `feat/<id>-<slug>`, locks contracts before fan-out, performs all integration merges (never delegates conflict resolution to context-blind workers), and may appeal an Overseer rejection up to **2 times** by citing the exact violated/satisfied contract clause.
     - **Workers (Stateless Subagents):** Execute atomic tasks against disjoint `target_files` (using `Workspace: "share"` when parallelized) and return concise summaries with actual verification command outputs.
     - **Overseer (Upgraded `review` Skill):** Runs fresh read-only reviewers seeing only requirements, `git diff`, and deterministic check outputs—never worker chat history.
   - **Worker Roster (by Contract Boundary):**
     1. **Contract & Schema Worker** (`src/chunk_me/schemas/`, `src/chunk_me/db/`, `alembic/`, `frontend/src/api/types.ts`) — runs first to lock Pydantic ↔ TypeScript parity and migrations.
     2. **Backend / RAG Worker** (`src/chunk_me/{api,services,agents,core,bench,observability}`).
     3. **Frontend UI Worker** (`frontend/src/components/` and hooks against locked `api/types.ts`).
     4. **Test & Verification Worker** (`tests/`, Vitest, Playwright E2E).
   - **Atomic Task Contract (`start-issue/SKILL.md`):** Explicitly declare disjoint `target_files`, `existing_tests: immutable` default, explicit `new_tests_allowed_in` allowlist, exact verification commands, and `Workspace: "share"` when parallelizing.
   - **Clean-Slate Legacy Handoff:** Replacement workers start from a clean context with only a distilled handoff note (attempted approach, confirmed constraints, exact failure point, concrete advice — never raw chat history). Authored by the outgoing agent on standard failure; authored by the **Overseer** on `TAMPERING`.
   - **Budget, Escalation & Model Routing:**
     - Max **2 Worker attempts** per task; the **3rd failure** triggers a mandatory Overseer **Root-Cause Audit** diagnosing `worker_fault` vs. `spec_fault`.
     - Max **3 review rounds** and max **2 clause-cited Tech Lead appeals** per finding; deadlocks escalate to the human owner.
     - Blast-radius check via `target_files` vs. `git diff` (`scope_drift_files`).
     - Top reasoning tier for Tech Lead / Planner and Overseer reviewers; faster execution tier for well-scoped Worker tasks (escalating to reasoning tier for high-risk concurrency, security, or LangGraph state-machine tasks).
   - **Overseer Upgrades (`review/SKILL.md` & `critic-rubric.md`):**
     - Semantic **Anti-Cheat Audit** covering weakened assertions (`toBeTruthy` / `toBeDefined`), hardcoded stubs, unauthorized edits to existing tests, and edits outside planned `target_files`.
     - Explicit **Anti-Bureaucracy Clause** barring rejections over subjective style preferences absent from repository rules or task specs.
     - Step 5 invokes `uv run python scripts/agent_metrics.py record-review ...`.
   - **Ship Integration (`ship/SKILL.md`):**
     - Step 7 invokes `uv run python scripts/agent_metrics.py record-ship ...` capturing final gate status, `scope_drift_files`, and `protocol_version`.

4. **Empirical Metrics & Gap Diagnostics CLI (`scripts/agent_metrics.py`):**
   - **`.agent-metrics/runs.jsonl` Record Schema (validated via Pydantic v2):**
     - `ts`, `record_type` (`"review"` | `"ship"`), `feature_id`, `branch`, `protocol_version`, `verdict` (`"CLEAN_PASS"` | `"ESCALATED"`), `rounds_to_pass`
     - `reviewers`: map of reviewer name -> `{ raised, confirmed, dismissed }`
     - `confirmed_by_category` & `confirmed_by_severity` counts
     - `worker_replacements`, `tampering_events`, `root_cause_audits` (`{ worker_fault, spec_fault }`)
     - `scope_drift_files`, `planned_files_count`, `touched_files_count`
   - **CLI Subcommands:**
     - `baseline`: mines historical `git log` for past merged features (`feat/*` merges, `review(round-*)` rework churn, and subsequent `fix:` commits touching recently merged files) to establish a retrospective `v0-baseline` snapshot.
     - `record-review` / `record-ship`: validates and appends a structured record to `.agent-metrics/runs.jsonl`.
     - `summary`: computes the **8-KPI Scorecard** grouped by `protocol_version`:
       1. Escaped Defect Rate (post-merge `fix:` commits)
       2. Hook Deny Rate by `rule_id`
       3. Gate First-Pass Rate per tool (`ruff`, `mypy`, `pytest`, `npm_build`, `npm_test`)
       4. Reviewer Precision % (`confirmed / raised`) per reviewer
       5. Top Confirmed Finding Categories
       6. Mean Rounds to `CLEAN_PASS`
       7. Root-Cause Split (`spec_fault` vs. `worker_fault`)
       8. Scope Drift % (`unplanned_files / total_touched_files`)
     - `gaps`: evaluates deterministic diagnostic thresholds and outputs prioritized gaps with concrete fixes:
       - Reviewer precision `< 55%` -> tighten rubric & reinforce Anti-Bureaucracy.
       - Finding category recurring in `>= 3` runs -> promote left into a deterministic `PreToolUse` hook or checklist gate.
       - `spec_fault > 20%` -> tighten `docs/features/*/plan.md` contract template (lock signatures + `target_files`).
       - Escaped defect `> 0` -> P0 regression test + new hook rule or reviewer check.
   - **Small-N SPC Cadence:** Act immediately at `N = 1` on any `TAMPERING` event, `.env` access attempt, or escaped defect; tune rules and rubrics every 3–5 shipped features using `gaps`.

### Verification Steps & Definition of Done
1. `uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest -v` -> all new hook, metric, and existing backend tests pass; `AGENTS.md` remains `< 3000` bytes.
2. `uv run python scripts/agent_metrics.py --help` and `uv run python scripts/agent_metrics.py baseline` succeed cleanly offline against current repo history.
3. `uv run python scripts/agent_metrics.py summary` and `uv run python scripts/agent_metrics.py gaps` run cleanly on both empty and fixture `.agent-metrics/` directories without error.
4. `git check-ignore -v .agent-metrics/events.jsonl` confirms `.agent-metrics/` is git-ignored.
5. Append Milestone 22 entry to `docs/DEV_LOG.md` and mark Milestone 22 `Done` in `docs/PLAN.md`.

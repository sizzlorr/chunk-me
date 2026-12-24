# Feature Spec: Hybrid Agent Governance Rebuild & Empirical Process Metrics

- **ID:** `m22`
- **Source:** [docs/plan/milestone-22-agent-governance-metrics.md](../../plan/milestone-22-agent-governance-metrics.md)
- **Branch:** `feat/m22-agent-governance-metrics`
- **Date:** 2026-12-24

## 1. Objective
Evolve `.agents/` governance into a lean, evidence-driven **2.5-tier model** tailored to `chunk_me` (`Human = Executive`, `Main Coordinator = Tech Lead`, `Specialized Subagents = Stateless Workers` via `Workspace: "share"`, `Upgraded review Skill = Independent Overseer`), enforce syntactic anti-cheat / secret-access / destructive-command bans deterministically in `PreToolUse` hooks, and measure real-world governance effectiveness passively using git-ignored `.agent-metrics/` JSONL logs plus an offline diagnostics CLI (`scripts/agent_metrics.py`).

## 2. Scope & Non-Goals
- **In Scope:**
  - `.gitignore` entry for `.agent-metrics/`.
  - Shared stdlib-only hook helpers (`.agents/hooks/_common.py`) and fail-open, secret-redacted hook telemetry helper (`.agents/hooks/_metrics.py`).
  - Hardened `pre_edit_guard.py` (secret file edits + syntactic anti-cheat checks + `hook_deny` events).
  - Hardened `pre_command_guard.py` (secret file reads + destructive git/SQL + direct push to `main` + `hook_deny` events).
  - `stop_ruff_check.py` `stop_lint_fail` event emission.
  - Passive `post_command_metrics.py` `PostToolUse` gate observer wired into `.agents/hooks.json`.
  - Governance upgrades to `.agents/skills/start-issue/SKILL.md`, `.agents/skills/review/SKILL.md`, `.agents/skills/review/references/critic-rubric.md`, and `.agents/skills/ship/SKILL.md`.
  - Offline CLI `scripts/agent_metrics.py` (`baseline`, `record-review`, `record-ship`, `summary`, `gaps`) backed by `scripts/agent_metrics_core.py`.
  - Unit tests in `tests/unit/test_agent_hooks.py` and `tests/unit/test_agent_metrics.py`.
- **Out of Scope / Non-Goals:**
  - Zero database schema changes or Alembic migrations.
  - Zero changes to `src/chunk_me/` or `frontend/` runtime application code.
  - Zero new Python or frontend dependencies (hooks are stdlib-only; `scripts/agent_metrics.py` uses stdlib + existing `pydantic`).
  - No remote `story/*` / `task/*` branch hierarchy, no separate LLM "Executive/CEO" agent, and no mandatory per-task private journals.
  - Do not edit `docs/DEV_LOG.md` or mark M22 `Done` in `docs/PLAN.md` (deferred to `ship`).

## 3. Functional Requirements
1. **FR-1 — Deterministic Hook Enforcement:**
   - `pre_edit_guard.py` blocks edits to `.env`/`.env.prod`/`.env.local` (allowing `.example`/`.sample`/`.template`) and blocks syntactic anti-cheat patterns (`# noqa`, `@pytest.mark.skip`/`skipif`, bare `except: pass` / `except Exception: pass`, `@ts-ignore`/`@ts-nocheck`, `eslint-disable`, `as any`, `(it|test|describe).(skip|only)(`) across code paths while exempting `tests/unit/test_agent_hooks.py`.
   - `pre_command_guard.py` blocks reading `.env`/`.env.*` (excluding `.example`/`.sample`/`.template`), destructive git (`push --force`/`-f`/`--force-with-lease`, `reset --hard`, `clean -f*`), direct pushes to `main`/`master`, and destructive SQL (`DROP DATABASE|TABLE|SCHEMA`).
2. **FR-2 — Passive Zero-Overhead Telemetry:**
   - `.agents/hooks/_metrics.py` emits JSONL records to `.agent-metrics/events.jsonl` tagged with `ts`, `branch`, `protocol_version`, `event_type`, `hook`, and optional redacted metadata (`rule_id`, `tool`, `passed`, `exit_code`, `target`).
   - `post_command_metrics.py` observes `run_command` executions for `ruff`, `mypy`, `pytest`, `npm run build`, and `npm test`, emitting `gate_run` events without modifying command behavior.
   - `stop_ruff_check.py` emits `stop_lint_fail` when forcing continuation.
   - All telemetry honors `CHUNKME_AGENT_METRICS_DISABLED` and `CHUNKME_AGENT_METRICS_DIR` for clean test isolation and fails open on any I/O error.
3. **FR-3 — Hybrid 2.5-Tier Governance Protocol:**
   - `start-issue/SKILL.md` defines the 4-role contract-boundary Worker Roster, Atomic Task Contract (disjoint `target_files`, `existing_tests: immutable` default, `new_tests_allowed_in`, verification commands, `Workspace: "share"`), retry budget (max 2 attempts before 3rd-failure Root-Cause Audit), model routing guidelines, and clean-slate Legacy Handoff authorship rules.
   - `review/SKILL.md` and `critic-rubric.md` add semantic Anti-Cheat auditing (`ANTI_CHEAT`), the Anti-Bureaucracy rule, max 2 clause-cited Tech Lead appeals, 3rd-iteration Root-Cause Audit (`worker_fault` vs. `spec_fault`), and Step 5 `record-review` invocation.
   - `ship/SKILL.md` invokes `record-ship` with automatic scope drift detection from `plan.md`.
4. **FR-4 — Empirical Metrics & Diagnostics CLI (`scripts/agent_metrics.py`):**
   - Subcommands: `baseline`, `record-review`, `record-ship`, `summary`, and `gaps`.
   - Computes the 8-KPI scorecard grouped by `protocol_version` (Escaped Defect Rate, Hook Deny Rate by `rule_id`, Gate First-Pass Rate per tool, Reviewer Precision %, Top Confirmed Finding Categories, Mean Rounds to `CLEAN_PASS`, Root-Cause `spec_fault` vs `worker_fault` Split, Scope Drift %).
   - Evaluates deterministic SPC diagnostic thresholds (`P0` immediate action at `N >= 1` for tampering, secret access, or escaped defects; `P1`/`P2` process-tuning triggers for precision, recurring categories, `spec_fault`, gate pass rate, rounds, drift, and repeated denies).
5. **FR-5 — Test Coverage & Isolation:**
   - Unit tests verify every new hook rule, false-positive exemption, redaction, fail-open behavior, gate observation, Pydantic schema validation, git baseline mining, KPI rollups, scope drift, and gap detection.

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Production RAG/ingestion/retrieval pipelines are completely untouched; default baseline behavior remains clean.
- **Async / Concurrency:** N/A (offline hooks, skills, and CLI tooling; no FastAPI event-loop changes).
- **Auth & Isolation:** Telemetry redacts `Bearer` tokens, API keys (`sk-`, `AIza`, `ghp_`), and `KEY/TOKEN/PASSCODE/SECRET/PASSWORD` assignments before writing to disk.
- **Observability:** Local `.agent-metrics/` is git-ignored; no external network calls or Langfuse changes.
- **Stack Guardrails:** Zero forbidden dependencies; hooks remain Python 3.12 stdlib-only; `AGENTS.md` remains strictly `< 3000` bytes; `mypy --strict` passes cleanly.

## 5. Schemas & Contracts
- **`.agent-metrics/events.jsonl`:**
  `{ ts, branch, protocol_version, event_type ("hook_deny" | "gate_run" | "stop_lint_fail"), hook, rule_id?, tool?, passed?, exit_code?, target? }`
- **`.agent-metrics/runs.jsonl`:**
  `{ ts, record_type ("review" | "ship"), feature_id, branch, protocol_version, verdict ("CLEAN_PASS" | "ESCALATED"), rounds_to_pass, reviewers, confirmed_by_category, confirmed_by_severity, worker_replacements, tampering_events, root_cause_audits, scope_drift_files, planned_files_count, touched_files_count }`

## 6. Edge Cases & Failure Modes
- **Hook self-blocking:** `tests/unit/test_agent_hooks.py` intentionally contains forbidden pattern strings and is explicitly exempted from anti-cheat checks in `pre_edit_guard.py`.
- **Directive comments vs. regular comments:** `# noqa`, `@ts-ignore`, `@ts-nocheck`, and `eslint-disable` are checked on raw text; code patterns (`as any`, `skip`, `except: pass`, `os.environ`, `EventSource`) are checked on comment-stripped text.
- **Chained command failure attribution:** When a chained shell command containing multiple gate tools fails, `post_command_metrics.py` records `tool="gate_chain"` instead of blaming unexecuted downstream tools.
- **Corrupt or missing JSONL files:** `load_events` / `load_runs` skip malformed lines and return clean empty lists on missing files.
- **Unwritable metrics directory:** `_metrics.py` catches `(OSError, ValueError, TypeError, subprocess.SubprocessError)` and fails open so hooks never stall or break.
- **Small-N SPC discipline:** Act immediately at `N = 1` on `TAMPERING`, `.env` access attempts, or escaped defects; tune rules every 3–5 features.

## 7. Acceptance Criteria
- [x] `.agent-metrics/` is git-ignored (`git check-ignore -v .agent-metrics/events.jsonl`).
- [x] `.agents/hooks/_metrics.py` emits fail-open, secret-redacted JSONL events.
- [x] `pre_edit_guard.py`, `pre_command_guard.py`, `stop_ruff_check.py`, and `post_command_metrics.py` enforce all M22 rules and emit telemetry cleanly.
- [x] `.agents/hooks.json` registers `chunkme-command-metrics` (`PostToolUse` on `run_command`).
- [x] `start-issue`, `review`, `critic-rubric.md`, and `ship` reflect the 2.5-tier governance and metrics recording flow.
- [x] `scripts/agent_metrics.py` passes `mypy --strict` and runs `baseline`, `record-review`, `record-ship`, `summary`, and `gaps` cleanly offline.
- [x] `uv run ruff check . && uv run ruff check .agents/hooks && uv run ruff format --check . && uv run ruff format --check .agents/hooks && uv run mypy . && uv run pytest -v && (cd frontend && npm run build)` all exit `0`.

# Implementation Plan: Hybrid Agent Governance Rebuild & Empirical Process Metrics

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m22-agent-governance-metrics`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| Config / Ignore | `.gitignore` | Ignore local `.agent-metrics/` telemetry directory |
| Hooks (Guardrails + Telemetry) | `.agents/hooks.json`, `.agents/hooks/_common.py`, `.agents/hooks/_metrics.py`, `.agents/hooks/pre_edit_guard.py`, `.agents/hooks/pre_command_guard.py`, `.agents/hooks/stop_ruff_check.py`, `.agents/hooks/post_command_metrics.py` | Zero-token deterministic enforcement, shared stdlib shell/path helpers, fail-open secret-redacted JSONL emission, and passive gate observation |
| Governance Skills | `.agents/skills/start-issue/SKILL.md`, `.agents/skills/review/SKILL.md`, `.agents/skills/review/references/critic-rubric.md`, `.agents/skills/ship/SKILL.md` | 2.5-tier roles, worker roster, atomic task contracts, legacy handoff, anti-cheat/anti-bureaucracy overseer rules, appeals, and metric recording |
| Metrics CLI | `scripts/agent_metrics.py`, `scripts/agent_metrics_core.py` | Offline Pydantic-validated CLI (`baseline`, `record-review`, `record-ship`, `summary`, `gaps`) and cohesive core analytics module |
| Tests | `tests/unit/test_agent_hooks.py`, `tests/unit/test_agent_metrics.py` | Unit tests for guards, exemptions, redaction, fail-open writes, gate observer, git baseline mining, KPI math, scope drift, and gap diagnostics |

## 2. Ordered Implementation Checklist
- [x] **1.** Create branch `feat/m22-agent-governance-metrics` from `main` and draft `spec.md` & `plan.md` (`docs/features/m22-agent-governance-metrics/`).
- [x] **2.** Add `.agent-metrics/` to `.gitignore`.
- [x] **3.** Implement stdlib-only fail-open, secret-redacted telemetry emitter (`.agents/hooks/_metrics.py`).
- [x] **4.** Harden `.agents/hooks/pre_edit_guard.py` with secret-file edit guard, syntactic anti-cheat guards (raw directive comments + stripped code checks, exempting `tests/unit/test_agent_hooks.py`), and `hook_deny` emission.
- [x] **5.** Harden `.agents/hooks/pre_command_guard.py` with secret-file read guard, destructive git/SQL guards, direct push to `main`/`master` guard, and `hook_deny` emission.
- [x] **6.** Update `.agents/hooks/stop_ruff_check.py` to emit `stop_lint_fail` on forced continuation.
- [x] **7.** Implement `.agents/hooks/post_command_metrics.py` and register `chunkme-command-metrics` in `.agents/hooks.json`.
- [x] **8.** Upgrade `.agents/skills/start-issue/SKILL.md`, `.agents/skills/review/SKILL.md`, `.agents/skills/review/references/critic-rubric.md`, and `.agents/skills/ship/SKILL.md`.
- [x] **9.** Implement `scripts/agent_metrics.py` (`baseline`, `record-review`, `record-ship`, `summary`, `gaps`).
- [x] **10.** Expand `tests/unit/test_agent_hooks.py` (with `CHUNKME_AGENT_METRICS_DISABLED=1` isolation default) and create `tests/unit/test_agent_metrics.py`.
- [x] **11.** Run all quality gates, CLI smoke checks, and `git check-ignore`, then commit on `feat/m22-agent-governance-metrics`.

## 3. Verification Commands
- `uv run ruff check . && uv run ruff check .agents/hooks`
- `uv run ruff format --check . && uv run ruff format --check .agents/hooks`
- `uv run mypy .`
- `uv run pytest -v`
- `cd frontend && npm run build`
- `uv run python scripts/agent_metrics.py --help`
- `uv run python scripts/agent_metrics.py baseline`
- `uv run python scripts/agent_metrics.py summary`
- `uv run python scripts/agent_metrics.py gaps`
- `git check-ignore -v .agent-metrics/events.jsonl`

## 4. Risks & Gotchas
- **Raw vs. comment-stripped checks:** Directive comments (`# noqa`, `@ts-ignore`, `@ts-nocheck`, `eslint-disable`) must match raw text, whereas code patterns (`as any`, `@pytest.mark.skip`, `except: pass`, `os.environ`, `EventSource`) must match comment-stripped text to avoid false positives on prose comments.
- **Self-blocking hook tests:** Exempt `tests/unit/test_agent_hooks.py` from anti-cheat edit checks so hook unit tests can safely contain literal forbidden strings.
- **Test pollution of `.agent-metrics/`:** Default `_run_hook` in `tests/unit/test_agent_hooks.py` to `CHUNKME_AGENT_METRICS_DISABLED=1` and test emission exclusively against `tmp_path` via `CHUNKME_AGENT_METRICS_DIR`.
- **`AGENTS.md` budget:** Do not expand `AGENTS.md` (strictly `< 3000` bytes).

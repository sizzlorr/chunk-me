---
name: retro
description: >-
  Invoke only when explicitly requested by the user to run a retrospective on
  recent sessions, hook telemetry, and agent harness effectiveness.
---

# Retrospective (`chunk_me`)

Audits the coding agent's environment (hooks, tests, rules, skills, and `AGENTS.md`) using empirical telemetry and recent git churn.

---

## Steps

1. **Gather primary evidence:**
   ```bash
   uv run python scripts/agent_metrics.py summary
   uv run python scripts/agent_metrics.py gaps
   git log --oneline -n 20
   wc -c AGENTS.md
   ```
   Read [AGENTS.md](../../../AGENTS.md), `.agents/hooks/`, `.agents/rules/`, and any skills implicated by recent friction or `gaps` output.

2. **Audit 7 improvement axes:**
   - **Navigation:** hidden file dependencies or missing context pointers that slowed discovery.
   - **Automated checks:** recurring mistakes that a deterministic hook, AST test, or lint rule could catch.
   - **Coding standards vs. linters:** classify every rule before proposing it — **mechanical** (syntactic pattern, banned API, import edge) → deterministic hook/test; **judgement call** (coupling, readability, contract fidelity) → review-time rubric only.
   - **`AGENTS.md` bloat:** content that belongs in scoped `.agents/rules/`, hooks, or reference files (must stay strictly `< 3000` bytes).
   - **Tool economy:** noisy or redundant commands/prompts wasting context tokens.
   - **No-ops & sediment:** stale rules, duplicated invariants, or instructions the model already obeys by default.
   - **Information access:** missing read-only diagnostics or redacted log access that forced guessing.

3. **Apply Git-Hotspot YAGNI:** Only propose structural/refactoring improvements in modules with active recent churn in `git log --oneline -n 20`.

4. **Prioritise & report:** Present findings ordered by severity/ROI with concrete target files (`hook/test` vs `review rubric` vs `prune`), and **wait for user approval** before editing harness files.

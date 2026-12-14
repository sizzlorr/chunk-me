---
name: review
description: >-
  Runs simultaneous integrated code and spec review alongside a separate SOLID
  and architectural-layering critic subagent, confirms real findings, applies
  fixes, and iterates through up to three review rounds until a clean pass.
---

# Review (`chunk_me`)

Adversarial dual-agent review workflow for `chunk_me`. Runs a Spec & Code Reviewer and an Architecture Critic simultaneously in read-only isolation, triages findings, fixes confirmed blocking issues, re-runs quality gates, and loops up to 3 rounds until clean.

---

## Step 1 — Gather Review Context

1. Confirm you are in the target feature worktree/branch (not `main`, unless reviewing uncommitted changes intentionally).
2. Inspect working tree state and branch diff:
   ```bash
   git status -sb
   git diff --stat main...HEAD
   ```
   Include any uncommitted changes (`git diff` / `git diff --cached`) in the review scope if present.
3. Locate the active feature spec and plan:
   - Check `docs/features/*/spec.md` and `docs/features/*/plan.md` added on this branch (or the relevant `docs/plan/milestone-*.md` if working from a milestone).
4. Read [AGENTS.md](../../../AGENTS.md) so both review criteria and fixes respect all project guardrails.

---

## Step 2 — Define & Launch Dual Read-Only Reviewers (Parallel)

Define two read-only subagent types via `define_subagent` (both with `EnableWriteTools: false` and `EnableSubagentTools: false`):

1. **`spec-code-reviewer`**
   - **Focus:** Functional correctness, spec & plan completeness, edge cases, bug hunting, test quality, and `AGENTS.md` invariants (baseline-first & opt-in configurability so default settings stay clean and features are toggleable, async discipline with `asyncio.to_thread` / `asyncio.Semaphore`, Bearer JWT iframe-safe auth, `is_demo=True` OR `session_id` isolation, read-only demo protection, per-side SSE `error` isolation in `asyncio.TaskGroup`, `frontend/src/api/types.ts` parity, `fetch()` + `ReadableStream` SSE).
2. **`architecture-critic`**
   - **Focus:** Strict SOLID principles (SRP, OCP, LSP, ISP, DIP) and `chunk_me` architectural layering (`api/v1` -> `services`/`agents` -> `db`/`schemas`/`core`, plus `observability`), checking [references/critic-rubric.md](./references/critic-rubric.md).

In **each round** (`round = 1..3`), launch **fresh** instances of **both** subagents **simultaneously** in the same turn using two parallel `invoke_subagent` calls (fresh instances ensure the updated diff is evaluated without anchoring on prior rounds).

Provide each subagent with:
- The worktree root path and branch name
- Exact diff commands/files (`git diff main...HEAD`, plus any uncommitted files)
- Paths to `spec.md`, `plan.md`, `AGENTS.md`, and (for `architecture-critic`) `.agents/skills/review/references/critic-rubric.md`
- Required output schema per finding:
  - `severity`: `CRITICAL | HIGH | MEDIUM | LOW`
  - `category`: (e.g., `SPEC_GAP`, `BUG`, `SECURITY`, `ASYNC`, `SOLID_SRP`, `SOLID_DIP`, `LAYERING`, `TEST_GAP`)
  - `location`: `relative/path.py:line`
  - `evidence`: concise factual description of what the code does and why it violates the spec, invariant, or SOLID/layering rule
  - `recommended_fix`: concrete minimal change

Stop calling tools and wait for both subagent messages to arrive (never poll).

---

## Step 3 — Triage & Confirm Findings

Once both `spec-code-reviewer` and `architecture-critic` report back:

1. Deduplicate overlapping findings across both reviewers.
2. **Verify every finding directly** by reading the cited files/lines yourself:
   - Mark as **CONFIRMED** only if the issue actually exists in the current code and is a real defect, spec gap, security/isolation flaw, or material SOLID/layering violation.
   - Mark as **DISMISSED** if it is a false positive, misread symbol, or over-engineered abstraction that would violate `AGENTS.md` simplicity. Record a 1-line rationale for each dismissed item.
3. Classify by blocking threshold:
   - **Blocking:** `CRITICAL`, `HIGH`, `MEDIUM`
   - **Non-blocking:** `LOW` / Nits (record in the final report without blocking or looping)

---

## Step 4 — Fix, Re-verify, and Loop (Max 3 Rounds)

- **If zero confirmed blocking (`CRITICAL`/`HIGH`/`MEDIUM`) issues remain:**
  - Declare **CLEAN PASS** and proceed to Step 5.
- **If 1+ confirmed blocking issues remain:**
  - If `round == 3`: **STOP** and escalate to the user with a structured unresolved-issues report (exact remaining findings, why they persisted after 3 rounds, and concrete options to resolve or waive). Do not loop past 3 rounds.
  - Otherwise (`round < 3`):
    1. Apply minimal, targeted fixes for all confirmed blocking issues, preserving existing docstrings/comments and avoiding speculative refactors.
    2. Re-run **all** `AGENTS.md` quality gates inside the worktree:
       ```bash
       uv run ruff check .
       uv run ruff format --check .
       uv run mypy .
       uv run pytest
       cd frontend && npm run build
       ```
    3. Commit the round's fixes on the feature branch:
       ```bash
       git add -A
       git commit -m "review(round-<N>): address confirmed review and critic findings"
       ```
    4. Start Round `N + 1` at Step 2 with fresh subagent instances reviewing the updated `git diff main...HEAD`.

---

## Step 5 — Final Review Report

Present a concise, factual summary:
1. **Verdict:** `CLEAN PASS` (or `ESCALATED AFTER 3 ROUNDS`)
2. **Round-by-Round Tally:** findings raised, confirmed, dismissed, and fixed per round
3. **Confirmed Fixes Applied:** bullet list with `file:line` links
4. **Non-Blocking Nits (`LOW`):** optional polish items logged for awareness
5. **Post-Fix Verification:** exact commands run after the final edit and observed pass/fail counts
6. **Next Step:** ready for the `ship` skill when `CLEAN PASS`.

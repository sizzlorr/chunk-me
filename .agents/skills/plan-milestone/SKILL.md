---
name: plan-milestone
description: >-
  Invoke only when explicitly requested by the user to draft a new ChunkMe
  milestone blueprint under docs/plan/ and register it in docs/PLAN.md without
  implementing code.
---

# Plan Milestone (`chunk_me`)

Design-only workflow mirroring `rag-design` for feature milestones: produces a standardized blueprint under `docs/plan/milestone-<NN>-<slug>.md` and registers it in [docs/PLAN.md](../../../docs/PLAN.md) — **stopping before any branch creation or production code changes**.

---

## Step 1 — Load Context & Derive Next Milestone ID

1. Read [docs/PLAN.md](../../../docs/PLAN.md), [AGENTS.md](../../../AGENTS.md), [GLOSSARY.md](../../../GLOSSARY.md), and [docs/OUT_OF_SCOPE.md](../../../docs/OUT_OF_SCOPE.md).
2. Inspect the latest `docs/plan/milestone-*.md` file to match house formatting and determine the next milestone number `M<NN>` (zero-padded).
3. Verify the proposal introduces zero permanently rejected concepts from `docs/OUT_OF_SCOPE.md` and respects the **Baseline-First** invariant.

---

## Step 2 — Resolve Decisions (Facts Silently, Decisions Explicitly)

- Look up existing repo facts (models, schemas, routes, recent git hotspots) yourself without asking the user.
- Grill **only** unresolved design decisions, phrasing each with a concrete recommended default so `"yes"` accepts it.
- **Optional — Design It Twice (one-way doors only):** If the milestone introduces a hard-to-reverse contract (Alembic migration, `config_hash` change, public API/LangGraph state machine), dispatch 3 fresh read-only subagents with competing constraints (*minimal 1–3 entry points*, *max extensibility*, *trivial baseline caller*), compare depth and locality, and lock one recommended design.

---

## Step 3 — Draft `docs/plan/milestone-<NN>-<slug>.md`

Follow the house blueprint format using canonical [GLOSSARY.md](../../../GLOSSARY.md) terms:
- Navigation header: `← [Master Plan](../PLAN.md) · [Prev: M<N-1>](milestone-<prev>.md)`
- **Goal & Scope** (explicitly separating in-scope work from non-goals)
- **Guardrails & Invariants** (Baseline-First opt-in config/toggle impact, pointer to `AGENTS.md` / `.agents/rules/`)
- **Test Seams** (highest public seam(s), what each catches/misses, external-only mocks)
- **Merge Danger** (**Door:** `one-way` vs `two-way`, **Blast Radius**)
- Optional **File Tree / Core Contracts** (avoid brittle line numbers or full implementations)

---

## Step 4 — Register in `docs/PLAN.md`

1. Update the header milestone range (`Milestones 1–<NN>`) in [docs/PLAN.md](../../../docs/PLAN.md).
2. Append the new row to the Milestone Index table with status `Planned` and a link to `plan/milestone-<NN>-<slug>.md`.

---

## Step 5 — Stop for Approval

Do **not** create a feature branch, modify `src/chunk_me/` or `frontend/`, or edit `docs/DEV_LOG.md`. Report:
- Links to the new `docs/plan/milestone-<NN>-<slug>.md` and updated `docs/PLAN.md`
- Key **Test Seams** and **Merge Danger** summary
- Next step: run `start-issue` on `m<NN>` once approved.

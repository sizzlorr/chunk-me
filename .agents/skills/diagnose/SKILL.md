---
name: diagnose
description: >-
  Systematic 6-phase diagnosis loop for hard bugs, flaky tests, and performance
  regressions in chunk_me. Use when debugging failing behavior, tracing
  SSE/async/DB issues, or diagnosing slowness.
---

# Diagnose (`chunk_me`)

Disciplined root-cause diagnosis loop for non-trivial bugs, flaky tests, and latency regressions. Use [GLOSSARY.md](../../../GLOSSARY.md) terms when reporting findings and redact every secret, token, API key, or passcode as `<REDACTED>` before quoting commands or logs.

---

## Phase 1 — Build a Tight, Red-Capable Feedback Loop *(Hard Gate)*

Do **not** read source code to build theories until you have run **one** fast, deterministic, agent-runnable command that reproduces the **exact reported symptom** and goes red on it (not merely "runs without crashing"):

- Failing pytest case: `uv run pytest tests/.../test_x.py::test_y -q`
- Bounded HTTP/SSE repro: `curl --max-time 10 ...` (reading secrets from env vars, never inline)
- Retrieval probe: `uv run python scripts/rag_bench.py retrieve ...`
- Headless Playwright repro (for frontend DOM/console/network bugs)
- Performance baseline: SQL `EXPLAIN (ANALYZE, BUFFERS)`, timing harness, or query counter

**Done when:** you have executed the command once and captured the exact red output (redacted).

If you genuinely cannot build a loop (missing env/data/trace), **stop**, list what you tried, and ask the user for a redacted artifact or permission to add temporary instrumentation.

---

## Phase 2 — Reproduce & Minimise

1. Confirm the red output matches the **user's exact symptom** (not a nearby unrelated error).
2. Shrink inputs, callers, config, and steps one at a time, re-running the loop after each cut, until every remaining element is load-bearing.

---

## Phase 3 — Hypothesise

Generate **3–5 ranked, falsifiable hypotheses** before editing code or running probes:

> Format: *"If `<X>` is the cause, then `<changing Y>` will make the bug disappear (or `<changing Z>` will make it worse)."*

Share the ranked list briefly if the user is active so domain knowledge can re-rank immediately.

---

## Phase 4 — Instrument

- Change **one variable at a time**; each probe must test a specific prediction from Phase 3.
- Tag every temporary debug log with a unique prefix (`[DEBUG-<short-id>]`) so cleanup is a single `grep`.
- **Performance branch:** measure baseline timing/query plan first, then bisect — avoid scattershot logs.

---

## Phase 5 — Fix + Regression Test

1. Confirm a **real public seam** exists that reproduces the bug pattern faithfully. If none exists, note that architectural gap explicitly in your final report.
2. Turn the minimised repro into a failing regression test at that seam and watch it go red. (If forcing red by mutating code/fixture, diff against a pristine copy to confirm the mutation landed.)
3. Apply the minimal fix and watch the regression test turn green.
4. Re-run the original (un-minimised) Phase 1 feedback loop and confirm it passes.

---

## Phase 6 — Cleanup

- [ ] Original Phase 1 repro passes.
- [ ] Regression test passes (or missing seam is documented).
- [ ] `grep -rn "\[DEBUG-" src/ tests/ frontend/src/` returns zero matches.
- [ ] Throwaway harnesses are deleted.
- [ ] Winning hypothesis is stated clearly in the final summary / commit message.

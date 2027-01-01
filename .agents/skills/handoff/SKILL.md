---
name: handoff
description: >-
  Invoke only when explicitly requested by the user to write a portable session
  handoff document or decide how to transition at a phase boundary.
---

# Handoff & Phase Boundaries (`chunk_me`)

Produces a portable, secret-redacted, pointer-only handoff document so a fresh agent session can resume work cleanly.

---

## Phase-Boundary Decision Tree *(Top to Bottom — First "Yes" Wins)*

Make this choice **only at a phase boundary** (never mid-phase):

1. **Can you continue in this session?** (Next phase needs this phase as a primary source, or plenty of context headroom remains.) → **Continue**.
2. **Is the current context irrelevant to what comes next?** (Exploration/dead ends are disposable.) → **`/clear`**.
3. **Does the work need to travel?** (New session/harness, new directory, colleague, or mid-phase side-task fork.) → **Write a `handoff` file** (below).
4. **Can the next task run AFK with tight scope?** (e.g., diff-only review, research lookup.) → **Dispatch a subagent** with a fresh context window.
5. **Otherwise** (relevant context, same workspace, staying in the loop): → **`/compact`** with a focus note describing what the next phase needs.

---

## Writing a Handoff Document

1. **Location:** Write outside the git repository — use `<appDataDir>/brain/<conversation-id>/scratch/handoff-<YYYYMMDD-HHMM>.md` (or `$TMPDIR` / `/tmp`).
2. **Header:** Start with exact date/time and a stale-state notice: *"Claims below were true at the timestamp above; verify `git status`, active branch, PRs, and running services before acting."*
3. **Pointer-only content:** Reference specs, plans, commits, diffs, and log files by path/URL instead of copying their contents verbatim.
4. **Strict redaction:** Replace all API keys, tokens, passcodes, and database credentials with `<REDACTED>`.
5. **Tailor & suggest skills:** Focus on the user's stated next-session goal and end with a `## Suggested Skills` section naming which `chunk_me` skills to invoke next (`start-issue`, `review`, `docs-sync`, `ship`, `diagnose`, `rag-design`, `rag-run`, `plan-milestone`, `env-status`).

---
name: start-issue
description: >-
  Starts a new feature or milestone in chunk_me by resolving a GitHub issue or
  local milestone, creating an in-place feature git branch, confirming the
  objective in a single message, drafting committed spec and plan docs, and
  implementing through all quality gates without pausing between phases.
---

# Start Issue (`chunk_me`)

End-to-end feature kickoff and implementation workflow for `chunk_me`. Supports both GitHub issues and local milestone blueprints (`docs/plan/milestone-*.md`).

## Workflow Rules

- **Continuous execution:** Ask at most **one** upfront clarifying message (Step 3), then proceed continuously through Spec -> Plan -> Implementation -> Quality Gates -> Commit without pausing between phases.
- **No feature flags:** Do **not** ask about, design, or introduce feature flags.
- **In-place branch workflow:** Do all feature reads, edits, tests, and commits directly in the repository checkout on branch `feat/<id>-<slug>` (do not create sibling worktrees). Ensure the working tree is clean before switching branches.
- **Defer `docs/DEV_LOG.md`:** Do **not** edit `docs/DEV_LOG.md` during `start-issue`; that happens in `ship`.

---

## Hybrid Governance & Subagent Delegation (M22)

Use this lean **2.5-tier model** when a feature benefits from parallelizing disjoint slices (never invent a separate LLM "Executive" tier or remote `story/*` / `task/*` branches):

- **Roles & Authority:**
  - **Executive (Human Owner):** Defines goals, hard constraints, and owns merges into `main`.
  - **Tech Lead (Main Coordinator):** Breaks goals into atomic tasks on `feat/<id>-<slug>`, locks shared contracts before fan-out, and performs all integration merges (never delegate merge-conflict resolution to context-blind workers).
  - **Workers (Stateless Subagents):** Execute narrow atomic tasks on disjoint `target_files` (use `Workspace: "share"` when running parallel workers) and return concise summaries plus actual verification command outputs.
  - **Overseer (Upgraded `review` Skill):** Audits diffs independently with fresh read-only context.
- **Worker Roster (by Contract Boundary):**
  1. **Contract & Schema Worker** (`src/chunk_me/schemas/`, `src/chunk_me/db/`, `alembic/`, `frontend/src/api/types.ts`) — runs **first** whenever cross-layer schemas or migrations change.
  2. **Backend / RAG Worker** (`src/chunk_me/{api,services,agents,core,bench,observability}`).
  3. **Frontend UI Worker** (`frontend/src/components/` and hooks against locked `frontend/src/api/types.ts`).
  4. **Test & Verification Worker** (`tests/`, Vitest, Playwright E2E).
- **Atomic Task Contract (required per worker delegation):**
  - Disjoint `target_files` allowlist (zero overlap across parallel workers).
  - `existing_tests: immutable` by default (prevent silent regression weakening).
  - Explicit `new_tests_allowed_in` allowlist when the task writes new tests.
  - Exact verification commands to run and report verbatim.
  - **Model Routing:** Top reasoning tier for Tech Lead / Overseer and high-risk tasks (concurrency, security/isolation, LangGraph state machines); fast execution tier for well-scoped CRUD, UI, and test slices.
- **Retry Budget & Clean-Slate Legacy Handoff:**
  - Max **2 Worker attempts** per task; on the **3rd failure**, run an Overseer **Root-Cause Audit** (`worker_fault` vs. `spec_fault`) before any further retry.
  - Replacement workers always start fresh with only a concise **Legacy Handoff** note (attempted approach, confirmed repo facts/constraints, exact failure point, concrete advice — never raw chat history). The outgoing agent writes the note on standard failure; the **Overseer** writes it on `TAMPERING`.

---

## Step 1 — Resolve Feature Input

Determine whether the user passed a **GitHub issue** or a **local milestone**:

1. **GitHub Issue** (`#42`, `42`, or `https://github.com/<owner>/<repo>/issues/42`):
   - Prefer `gh` CLI:
     ```bash
     gh issue view <num> --json number,title,body,labels,url,comments
     ```
   - If `gh` is missing or unauthenticated, fall back to the GitHub REST API (determining `<owner>/<repo>` from `git remote get-url origin`, e.g., `sizzlorr/chunk-me`):
     ```bash
     curl -sSL -H "Accept: application/vnd.github+json" \
       ${GITHUB_TOKEN:+-H "Authorization: Bearer $GITHUB_TOKEN"} \
       "https://api.github.com/repos/sizzlorr/chunk-me/issues/<num>"
     ```
   - If both fail (e.g., private repo without auth or offline), stop and give clear preflight instructions (`brew install gh && gh auth login`, or export `GITHUB_TOKEN`).
   - Derive `<id>` as `issue-<num>` and `<slug>` as a short lowercase kebab-case slug of the issue title.

2. **Local Milestone** (`milestone-14`, `m14`, `14`, or a `docs/plan/milestone-*.md` path):
   - Read the matching `docs/plan/milestone-*.md` file, plus [docs/SPEC.md](../../../docs/SPEC.md), [docs/PLAN.md](../../../docs/PLAN.md), and [AGENTS.md](../../../AGENTS.md).
   - Derive `<id>` as `m<NN>` (zero-padded, e.g., `m14`) and `<slug>` from the milestone filename (e.g., `spatial-pdf-tables`).

---

## Step 2 — Create Feature Branch & Verify Environment

1. Compute branch: `feat/<id>-<slug>`.
2. Check working tree cleanliness first:
   ```bash
   git status -sb
   ```
   If unrelated uncommitted changes exist, halt and ask the user before switching branches.
3. Sync `main` safely if `origin` is reachable:
   ```bash
   git fetch origin main
   ```
4. Create and check out the branch from `main` (or check out `feat/<id>-<slug>` if it already exists):
   ```bash
   git checkout -b "feat/<id>-<slug>" main
   ```
5. Verify the environment is ready:
   - Ensure `.venv` is synced (`uv sync --frozen` if needed).
   - If `frontend/node_modules` is missing and frontend changes or `npm run build` will run, run `npm ci` inside `frontend/`.
6. Execute **all** remaining steps in the repository root on `feat/<id>-<slug>`.

---

## Step 3 — Single Upfront Objective Clarification

Ask **at most one** concise clarifying message (using `ask_question` or a single grouped message) before drafting `spec.md` and `plan.md`:

- Summarize your understanding of the objective and key acceptance criteria from the issue/milestone.
- Ask only about genuine scope ambiguities, UX/API trade-offs, or out-of-scope boundaries.
- Do **not** ask about feature flags.
- If the issue/milestone already answers everything unambiguously, confirm the objective and proceed without unnecessary questions.

Once the user responds, **do not pause again** until Step 6 finishes.

---

## Step 4 — Draft Committed Spec & Plan

In the repository root on `feat/<id>-<slug>`, create:
- `docs/features/<id>-<slug>/spec.md`
- `docs/features/<id>-<slug>/plan.md`

Use the structures in [references/templates.md](./references/templates.md). Ensure both documents explicitly honor `AGENTS.md` invariants:
- **Baseline-First & Opt-In Configurability:** Every document must remain testable on clean default (baseline) settings; any new ingestion, chunking, retrieval, prompting, or multimodal feature must be explicitly configurable/toggleable (reflected in `config_hash` or per-run settings) rather than silently forced on.
- **Stack guardrails:** `LLMProvider` (`google-genai` + `openai.AsyncOpenAI`), `gemini-embedding-001` at 768 dims, local ONNX `flashrank` via `asyncio.to_thread`; never add `litellm`, `torch`, `sentence-transformers`, or Cohere.
- **Async & resilience:** Offload blocking/CPU work via `asyncio.to_thread`; bound concurrent LLM/embedding calls with `asyncio.Semaphore`; configure timeouts and `tenacity` retries; instrument with Langfuse tracing helpers.
- **DB & migrations:** SQLAlchemy 2.0 async (`select()`, `AsyncSession`), Alembic migrations for any schema changes, `pydantic-settings` (never `os.environ` in app logic).
- **Security & isolation:** Bearer JWT auth (never cookie auth, iframe-safe headers), queries scoped to `is_demo=True` OR `session_id == current_session.session_id`, block mutations on `is_demo=True`, per-side SSE `error` isolation in `asyncio.TaskGroup`.
- **Frontend parity:** Native `fetch()` + `ReadableStream` SSE (never `EventSource`), strict TypeScript parity with backend Pydantic schemas in `frontend/src/api/types.ts`.
- **Auditability:** Write `plan.md` with an explicit numbered `[ ]` checklist mapping each task to target files so `ship` can verify 100% completeness.

---

## Step 5 — Implement & Verify

1. Implement every item in `docs/features/<id>-<slug>/plan.md` in order, writing unit and/or integration tests alongside the code.
2. Check off completed items (`[x]`) in `docs/features/<id>-<slug>/plan.md` as you finish them.
3. Run **all** `AGENTS.md` quality gates in the repository root:
   ```bash
   uv run ruff check .
   uv run ruff format --check .
   uv run mypy .
   uv run pytest
   cd frontend && npm run build
   ```
4. Fix any lint, formatting, strict typing, test, or frontend build failures and re-run until every gate passes cleanly.

---

## Step 6 — Commit & Handoff

1. Inspect `git status` in the repository root to verify no `.env`, caches, or stray files are staged.
2. Stage and commit `docs/features/<id>-<slug>/` and all implementation + test files on `feat/<id>-<slug>`:
   ```bash
   git add -A
   git commit -m "feat(<id>): <concise summary>"
   ```
3. Report to the user:
   - Active branch (`feat/<id>-<slug>`)
   - Links to `spec.md` and `plan.md`
   - Exact verification commands run and their observed results
   - Next step recommendation: run the `review` skill on `feat/<id>-<slug>`.

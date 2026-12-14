# Feature Spec & Plan Templates

Use these templates when creating `docs/features/<id>-<slug>/spec.md` and `docs/features/<id>-<slug>/plan.md` inside the feature worktree.

---

## `spec.md` Template

```markdown
# Feature Spec: <Title>

- **ID:** `<id>` (e.g., `issue-42` or `m14`)
- **Source:** <GitHub Issue URL / #N or docs/plan/milestone-NN-*.md>
- **Branch:** `feat/<id>-<slug>`
- **Date:** YYYY-MM-DD

## 1. Objective
Concise statement of the problem being solved and the user/system outcome.

## 2. Scope & Non-Goals
- **In Scope:**
  - ...
- **Out of Scope / Non-Goals:**
  - ...

## 3. Functional Requirements
1. **FR-1:** ...
2. **FR-2:** ...

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** (Confirm default baseline path remains untouched/clean and list the explicit opt-in config parameter(s) / `config_hash` impact for this feature)
- **Async / Concurrency:** (e.g., `asyncio.to_thread` for CPU/blocking I/O, `asyncio.Semaphore` bounds, timeouts/retries)
- **Auth & Isolation:** (Bearer JWT, `is_demo=True` OR `session_id` scoping, read-only demo protection)
- **Observability:** (Langfuse trace/span hooks with typed no-op fallback)
- **Stack Guardrails:** (No `litellm`, `torch`, `sentence-transformers`, `EventSource`, cookie auth, or `os.environ`)

## 5. API, Schema & Database Contracts
- **Backend Schemas (`src/chunk_me/schemas/`):** ...
- **API Endpoints (`src/chunk_me/api/v1/`):** ...
- **Database / Alembic (`src/chunk_me/db/`, `alembic/versions/`):** ...
- **Frontend Types & UI (`frontend/src/api/types.ts`, `frontend/src/`):** ...

## 6. Edge Cases & Failure Modes
- ...

## 7. Acceptance Criteria
- [ ] ...
```

---

## `plan.md` Template

```markdown
# Implementation Plan: <Title>

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/<id>-<slug>`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `schemas/` | ... | Pydantic v2 models / discriminated unions |
| `db/` & `alembic/` | ... | SQLAlchemy 2.0 async models, repos, migrations |
| `services/` / `agents/` | ... | Business logic, LLM/retrieval orchestration |
| `api/v1/` | ... | FastAPI route validation, DI, response mapping |
| `frontend/src/` | ... | `api/types.ts` parity, UI components, SSE client |
| `tests/` | ... | Unit & integration test coverage |

## 2. Ordered Implementation Checklist
- [ ] **1.** ... (`path/to/file.py`)
- [ ] **2.** ... (`path/to/file.py`)
- [ ] **3.** ... (`frontend/src/api/types.ts`, `frontend/src/...`)
- [ ] **4.** ... (`tests/unit/...`, `tests/integration/...`)

## 3. Verification Commands
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- ...
```

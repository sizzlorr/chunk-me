# Architecture Critic Rubric (`chunk_me`)

Use this rubric during `architecture-critic` reviews to evaluate SOLID principles and `chunk_me` architectural layering strictly against real code in the diff.

---

## 1. `chunk_me` Layering & Dependency Direction

Allowed dependency flow is strictly top-down:

```text
api/v1/ (HTTP, SSE, DI, request/response mapping)
   │
   ├──> agents/ (LangGraph StateGraph, HITL interrupt(), node orchestration)
   │       │
   │       └──> services/ (parsing, chunking, embeddings, retrieval, reranking, LLM, evals)
   │               │
   │               └──> db/ (SQLAlchemy 2.0 async models & repositories)
   │
   └──> schemas/ (Pydantic v2 contracts & discriminated unions — shared DTOs)
   └──> core/ (config Settings, DB/Redis pools, JWT auth, rate-limit, budget, logging)
   └──> observability/ (Langfuse tracing & typed no-op fallback)
```

> **Deterministic Enforcement Note:** Static Python import-direction checks are enforced automatically by `tests/unit/test_layer_boundaries.py`, and frontend import-boundary / cycle checks are enforced by `cd frontend && npm run lint:boundaries`. Focus `architecture-critic` review on **semantic** layering leaks, coupling, SOLID, and test-seam quality beyond what static import checks catch.

### Layer Rules & Red Flags
| Layer | Must Own | Must NOT Contain |
| :--- | :--- | :--- |
| `src/chunk_me/api/v1/` | Route declarations, FastAPI `Depends`, auth/session extraction, HTTP status/SSE framing | Raw SQLAlchemy `select()`/`session.execute()` queries, business orchestration, direct `google-genai`/`openai` SDK calls |
| `src/chunk_me/services/` | Domain logic, protocol implementations, concurrency/retry/timeout wrappers | FastAPI `HTTPException`, `Request`/`Response` objects, direct `os.environ` reads |
| `src/chunk_me/agents/` | LangGraph `StateGraph` wiring, state transitions, `interrupt()` HITL checkpoints | HTTP concerns, inline SQL queries bypassing `db/` or `services/` |
| `src/chunk_me/db/` | ORM models, typed async repository methods scoped by `is_demo` / `session_id` | FastAPI HTTP types, LLM/embedding SDK calls |
| `src/chunk_me/schemas/` | Pure Pydantic v2 `BaseModel`s & Discriminated Unions | Database sessions, I/O, service dependencies |
| `src/chunk_me/core/` | `Settings` (`pydantic-settings`), engine/pool factories, security, rate-limit, budget | Feature-specific business workflows |
| `frontend/src/api/` | `fetch()` + `ReadableStream` SSE client, `types.ts` mirroring backend schemas | `EventSource`, cookie auth assumptions, drifting types |

---

## 2. SOLID Checklist

1. **Single Responsibility (SRP)**
   - Are routers, services, and components focused on one cohesive responsibility?
   - Flag god-functions (>~80 lines doing parsing + DB + LLM + formatting in one function) or routers embedding business logic.
2. **Open/Closed (OCP)**
   - Are new chunking strategies, providers, or eval metrics integrated via existing registries, mappings, or Pydantic discriminated unions rather than scattering `if/elif` chains across unrelated modules?
3. **Liskov Substitution (LSP)**
   - Do concrete `LLMProvider` or service implementations honor return types, async signatures, exception contracts, and `Settings` invariants without surprising callers?
4. **Interface Segregation (ISP)**
   - Are protocols, dependencies, and React component props narrow and focused rather than forcing callers to pass huge unused context objects?
5. **Dependency Inversion (DIP)**
   - Do high-level workflows (`agents/`, Arena, Ingestion) depend on protocols/abstractions (`LLMProvider`, repositories, `Settings` injection) rather than instantiating raw SDK clients or reading `os.environ` directly?

---

## 3. Deep-Module & Semantic Test Heuristics

- **Deletion test:** Imagine deleting a wrapper/helper module. If complexity concentrates back across callers, it earns its keep; if complexity vanishes, it is a shallow pass-through worth inlining.
- **Seam discipline:** One adapter means a hypothetical seam; two adapters (e.g., production + test fake) means a real seam. Flag speculative ports with a single adapter.
- **Semantic test anti-patterns:**
  - *Tautological assertions:* recomputing expected values with the SUT's own formula instead of an independent known-good literal or spec value.
  - *Mock drift:* boundary mocks returning or raising shapes the real dependency never exhibits.
  - *Internal-collaborator mocking:* mocking internal modules instead of external boundaries (`LLMProvider`, HTTP, clock) so tests break on refactors.

---

## 4. Fowler Code-Smell Baseline (Non-Blocking `LOW` Judgement Calls)

Documented repo standards always override this baseline; skip anything already enforced by tooling:
- **Duplicated Code** · **Feature Envy** · **Data Clumps** · **Primitive Obsession** · **Repeated Switches** · **Shotgun Surgery** · **Divergent Change** · **Speculative Generality** · **Message Chains** · **Middle Man**

Report these only as non-blocking `LOW` judgement calls naming the smell and quoting the hunk.

---

## 5. `chunk_me` Guardrail Violations (Automatic `HIGH` or `CRITICAL`)

Consult [AGENTS.md](../../../../AGENTS.md), `.agents/rules/`, and [docs/OUT_OF_SCOPE.md](../../../../docs/OUT_OF_SCOPE.md) as the single source of truth; highlight violations of **Baseline-First & Opt-In Configurability**, async/concurrency discipline (`asyncio.to_thread`, `asyncio.Semaphore`), session/demo isolation (`is_demo=True OR session_id`), iframe-safe Bearer JWT auth, and Arena per-side SSE `error` isolation.

---

## 6. Proportionate Judgment & Anti-Bureaucracy Rule

Do **not** recommend speculative interfaces, factory-of-factory boilerplate, or splitting tiny 15-line helpers into separate files when a direct, explicit module already satisfies SOLID cleanly. **Anti-Bureaucracy Clause:** Never reject work over subjective naming, formatting, or style preferences absent from `AGENTS.md`, `.agents/rules/`, `spec.md`, or `plan.md`. Every finding must identify a concrete maintenance, coupling, or correctness cost grounded in a repository rule or task contract.

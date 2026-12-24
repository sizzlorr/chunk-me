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

## 3. `chunk_me` Guardrail Violations (Automatic `HIGH` or `CRITICAL`)

- Forcing any new ingestion, chunking, retrieval, prompting, or multimodal feature on unconditionally instead of keeping clean default baseline behavior intact and exposing the feature as an explicit, `config_hash`/run-scoped configurable option (violates **Baseline-First & Opt-In Configurability**).
- Adding banned dependencies (`litellm`, `torch`, `sentence-transformers`, Cohere, S3/MinIO).
- Blocking I/O or CPU-bound work (`pymupdf`, `flashrank`, sync file/network calls) inside `async def` without `asyncio.to_thread`.
- Unbounded concurrent LLM/embedding fan-out without `asyncio.Semaphore`.
- Missing `is_demo=True OR session_id == current_session.session_id` scoping or allowing mutations/deletes on `is_demo=True` documents.
- Emitting `X-Frame-Options: DENY` when `allow_iframe_embedding=True`, or relying on cookies instead of Bearer JWT.
- Arena `asyncio.TaskGroup` allowing one side's provider error to crash or cancel the other side instead of emitting a side-scoped `error` SSE event.
- Direct `os.environ` access in `src/chunk_me/` instead of `Settings`.

---

## 4. Proportionate Judgment & Anti-Bureaucracy Rule

Do **not** recommend speculative interfaces, factory-of-factory boilerplate, or splitting tiny 15-line helpers into separate files when a direct, explicit module already satisfies SOLID cleanly. **Anti-Bureaucracy Clause:** Never reject work over subjective naming, formatting, or style preferences absent from `AGENTS.md`, `.agents/rules/`, `spec.md`, or `plan.md`. Every finding must identify a concrete maintenance, coupling, or correctness cost grounded in a repository rule or task contract.

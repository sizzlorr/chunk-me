# AGENTS.md — Project Engineering Standards & Workflow

## 1. Workflow & Scope Control
- **Source of Truth:** Always read [docs/SPEC.md](docs/SPEC.md) and [docs/PLAN.md](docs/PLAN.md) before starting a milestone so implementation matches the locked-in architecture and contracts.
- **Product Invariant — Baseline-First & Opt-In Configurability:** Every uploaded or demo document must always remain testable on clean default (baseline) settings with zero hidden pipeline magic. All RAG/ingestion/retrieval enhancements (e.g., PDF spatial cleanup, table compression, contextual prefixes, reranking, parent-child hydration, custom instructions, figure vision indexing) must be explicitly configurable/toggleable (opt-in or parameter-controlled, included in canonical `config_hash` / run parameters) and never silently forced on across all runs.
- **Incremental Delivery:** Implement strictly ONE milestone per turn. After finishing a milestone, stop, summarize the changes, and wait for explicit developer approval before proceeding.
- **No Cargo-Cult or Legacy APIs:** Strictly use modern Python 3.12+ idioms (Pydantic v2 `model_validator` / Discriminated Unions, SQLAlchemy 2.0 `select()`, LangGraph `StateGraph` with `interrupt()`, `uv`). Never generate deprecated v1/legacy wrappers or role-playing preambles.
- **Verify Against Installed Packages:** Before writing library integrations, inspect `pyproject.toml` or installed package signatures rather than guessing APIs from memory.
- **Code Readability:** Write explicit, self-documenting code without hidden abstractions so the developer can easily review and audit every module.
- **Living Dev Log (`docs/DEV_LOG.md`):** At the end of every milestone, append a structured entry to `docs/DEV_LOG.md` covering:
  1. Architectural decisions and trade-offs.
  2. File structure and data flow walkthrough.
  3. Applied Python / AI engineering patterns.
  4. Exact CLI commands to run tests and verify the milestone.
  5. **Agent's Critical Reflection & Trade-offs:** Honest engineering assessment of current limitations, bottlenecks, and shortcuts.
  6. **Future Improvements:** Concrete ideas on how to upgrade this milestone in a v2 or high-scale production setup.
- **Engineering Post-Mortems (`docs/ENGINEERING_CHALLENGES.md`):** Append significant production bugs, RAG failure modes, and architectural trade-offs to [ENGINEERING_CHALLENGES.md](docs/ENGINEERING_CHALLENGES.md) using its structured 5-part template.

## 2. Locked-In Stack & Do-Not-Substitute Guardrails
- **LLM & Embeddings:** Use the `LLMProvider` protocol (`google-genai` for Gemini + `openai.AsyncOpenAI` for OpenRouter) and `gemini-embedding-001` at **768 dims**. Do **not** add `litellm`.
- **Reranking:** Use local ONNX `flashrank` (`ms-marco-MiniLM-L-12-v2`) offloaded via `asyncio.to_thread`. Do **not** add `sentence-transformers`, `torch`, or Cohere (keep the `$0/mo` Docker image lean).
- **Document Storage:** Parse PDFs (`pymupdf` / `pymupdf4llm`), `.md`, and `.txt` (up to ~10MB) and store normalized text & structural metadata directly in PostgreSQL. Do **not** add S3/MinIO or persistent local upload directories.
- **Automated Evals:** Keep `deepeval` in `--dev` dependencies only, gated behind `@pytest.mark.eval` so default `uv run pytest` runs stay fast, offline, and free of live LLM calls.
- **Observability:** Default to Langfuse Cloud with a graceful typed no-op fallback when Langfuse keys are unset; keep self-hosted Langfuse in `docker-compose.yml` strictly under `--profile observability`.

## 3. Python & Backend Constraints
- **Package Management:** Use `uv` exclusively (`uv add`, `uv run`). Never invoke `pip`.
- **Static Analysis & Typing:** All code must pass `ruff check`, `ruff format --check`, and `mypy --strict` with zero errors. Never weaken strictness on `src/chunk_me/`; isolate untyped third-party packages (e.g., `pymupdf`, `flashrank`) behind thin typed adapters with targeted `[[tool.mypy.overrides]]` only for those external modules.
- **Async Discipline:**
  - Never execute blocking I/O or CPU-heavy operations (PDF parsing, FlashRank inference) directly inside `async def` routes; offload via `asyncio.to_thread` or background tasks.
  - Bound all concurrent external LLM/embedding requests using `asyncio.Semaphore`.
- **Validation & Settings:** Use Pydantic v2 (`BaseModel`, `ConfigDict`, Discriminated Unions) for schemas and `pydantic-settings` for configuration. Never access `os.environ` directly in application logic.
- **Database Drivers & Cloud Readiness:**
  - Use SQLAlchemy 2.0 async API (`AsyncSession`, `select()`, `asyncpg` via `postgresql+asyncpg://`) with `pool_pre_ping=True`, `pool_recycle`, and `sslmode=require` mapped to `connect_args={"ssl": "require"}` for Neon Postgres.
  - Use `Alembic` for all schema migrations.
  - LangGraph's `AsyncPostgresSaver` requires `psycopg` (`postgresql://`), derived via `Settings.checkpoint_database_url`.
  - Support both `redis://` and Upstash TLS `rediss://` URLs.

## 4. Security, Isolation & Streaming Invariants
- **Iframe-Safe Auth:** Authenticate strictly via signed **Bearer JWT** (`Authorization: Bearer <token>`). Never rely on cookies for auth, and never emit `X-Frame-Options: DENY` when `allow_iframe_embedding=True` (Hugging Face Spaces iframe compatibility).
- **Session & Demo Isolation:** Scope all document, index, and arena queries to `is_demo=True` OR `session_id == current_session.session_id`. Block mutations/deletes on pre-seeded `is_demo=True` documents.
- **SSE Error Isolation:** Inside `asyncio.TaskGroup` Arena streaming, catch provider errors per side and emit a side-scoped `error` SSE event so a failure on Side A never cancels Side B.

## 5. AI & LLM Engineering Constraints
- **Structured Outputs:** Enforce Pydantic schemas for all agent routing decisions, chunking configs, and live `LLM-as-a-Judge` evaluation verdicts.
- **Observability & Resilience:** Instrument all LLM calls and LangGraph nodes for Langfuse tracing. Configure explicit timeouts and exponential backoff retries (`tenacity`) for provider API calls.

## 6. Frontend Constraints (Milestones 4–7)
- **Stack & Location:** Build under `frontend/` using Vite + React 19 + TypeScript (`strict: true`) + Tailwind CSS v4 + Lucide Icons.
- **SSE Client:** Never use browser `EventSource` (cannot send `POST` bodies or `Authorization` headers). Always use native `fetch()` + `ReadableStream` SSE parsing with `AbortController`.
- **Schema Parity:** Mirror backend Pydantic response models and the `ChunkingConfig` discriminated union strictly in `frontend/src/api/types.ts`.

## 7. Definition of Done
A milestone is complete ONLY when all of the following succeed:
1. `uv run ruff check .`
2. `uv run ruff format --check .`
3. `uv run mypy .`
4. `uv run pytest`
5. `cd frontend && npm run build` *(Milestones 4–7)*
6. `docs/DEV_LOG.md` is updated with the milestone summary and verification steps, and the completed milestone's status is marked `Done` in `docs/PLAN.md`.

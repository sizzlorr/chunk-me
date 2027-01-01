---
trigger: glob
globs: "src/chunk_me/api/**/*, src/chunk_me/services/**/*, src/chunk_me/agents/**/*, src/chunk_me/schemas/**/*, src/chunk_me/observability/**/*, src/chunk_me/main.py, src/chunk_me/lifespan.py"
description: "Locked-in AI/RAG stack, async discipline, auth/session isolation, SSE error isolation, and Langfuse tracing rules."
---

# AI, RAG, Async & Security Invariants

- **Locked-In AI Stack:**
  - `LLMProvider` protocol (`google-genai` for Gemini + `openai.AsyncOpenAI` for OpenRouter) and `gemini-embedding-001` at **768 dims**.
  - Local ONNX `flashrank` (`ms-marco-MiniLM-L-12-v2`) offloaded via `asyncio.to_thread` (keep the `$0/mo` Docker image lean).
- **Async & Resilience:**
  - Offload blocking I/O and CPU-heavy work (PDF parsing, FlashRank inference) via `asyncio.to_thread` or background tasks.
  - Bound concurrent external LLM/embedding calls with `asyncio.Semaphore`.
  - Configure explicit timeouts and `tenacity` exponential backoff retries for provider calls.
- **AI Contracts & Observability:**
  - Enforce Pydantic v2 structured outputs for LangGraph (`StateGraph` with `interrupt()`) routing, chunking configs, and live `LLM-as-a-Judge` verdicts.
  - Instrument LLM calls and LangGraph nodes for Langfuse Cloud tracing, with a typed no-op fallback when keys are unset.
- **Security, Isolation & Streaming:**
  - **Iframe-Safe Auth:** Signed **Bearer JWT** (`Authorization: Bearer <token>`) only — no cookie auth, and never emit `X-Frame-Options: DENY` when `allow_iframe_embedding=True`.
  - **Session & Demo Isolation:** Scope all document, index, and arena queries to `is_demo=True` OR `session_id == current_session.session_id`. Block mutations/deletes on `is_demo=True` documents.
  - **SSE Error Isolation:** Inside `asyncio.TaskGroup` Arena streaming, catch provider errors per side and emit a side-scoped `error` SSE event so Side A failures never cancel Side B.

# Out of Scope & Permanently Rejected Decisions

Read this before proposing new milestones, specs, or refactors so previously rejected designs are not re-suggested.

## 1. Feature Flags
- **Decision:** Do not introduce feature flags (LaunchDarkly, DB flag tables, or global env toggles hiding partial features).
- **Why:** ChunkMe's Baseline-First invariant already handles opt-in behavior through explicit, user-visible per-**Index** / per-**Side** configuration reflected in canonical `config_hash` and run parameters.

## 2. External Object Storage (`S3` / `MinIO`) & Persistent Local Upload Dirs
- **Decision:** Keep normalized document text, page metadata, and extracted figure thumbnails in PostgreSQL (~10 MB upload cap).
- **Why:** Preserves the single-container `$0/mo` deployment footprint (Neon Postgres + Cloud Run / HF Spaces) with zero extra storage infrastructure or ephemeral-disk data loss.

## 3. Heavy / Wrapper ML Dependencies
- **Decision:** Never add `litellm`, `torch`, `sentence-transformers`, or Cohere SDKs.
- **Why:** Use the typed `LLMProvider` protocol (`google-genai` + `openai.AsyncOpenAI`), `gemini-embedding-001` (768 dims), and local ONNX `flashrank` (`ms-marco-MiniLM-L-12-v2`) to keep Docker builds lean, fast, and deterministic.

## 4. Cookie-Based Auth & Browser `EventSource` SSE
- **Decision:** Never use session cookies for API auth or browser `EventSource` for Arena streaming.
- **Why:** Hugging Face Spaces embeds the app in an iframe where third-party cookies are blocked, and `EventSource` cannot send `Authorization: Bearer <jwt>` headers or `POST` JSON request bodies.

## 5. Multi-Tier LLM Executive Orchestration & Remote `story/*` / `task/*` Branches
- **Decision:** Keep the lean 2.5-tier governance model (`Human Owner` -> `Main Coordinator` -> `Stateless Workers` + independent `Overseer` review) on a single `feat/<id>-<slug>` branch with local workspace isolation.
- **Why:** Extra LLM management layers and nested remote branch hierarchies add coordination cost, context drift, and merge friction with no measurable quality gain on this repo.

## 6. Silent / Unconfigurable RAG Pipeline Magic
- **Decision:** Never force ingestion, cleanup, table compression, contextual prefixing, custom instructions, figure vision indexing, or reranking on unconditionally across all runs.
- **Why:** Violates the Baseline-First product invariant; every enhancement must remain opt-in and comparable against a clean default **Baseline**.

← [Master Plan](../PLAN.md) · [Prev: M3](milestone-03-hybrid-retrieval.md) · [Next: M5](milestone-05-dual-mode-arena.md)

# Milestone 4: LangGraph Ingestion Profiler Agent (HITL), Demo Seed & Frontend Shell (Part 1)

### Goal & Scope
Deliver the end-to-end Ingestion & Strategy Selection experience:
- **Backend:** Structural document analyzer, initial `GeminiProvider` structured-output client, LangGraph `StateGraph` with `AsyncPostgresSaver` and `interrupt()` HITL approval, document/index REST endpoints, and an idempotent demo seeder for 2–3 pre-indexed read-only demo documents.
- **Frontend (Part 1):** Scaffold `frontend/` (Vite + React 19 + TypeScript strict + Tailwind v4), Passcode Login Gate (Bearer JWT), interactive fracturing `ChunkMe` logo, and the complete Left Pane (demo/uploaded doc switcher, Profiler recommendation card, dynamic polymorphic strategy form, HITL Approve & Index trigger, indexing progress, and "+ Add Strategy").

### Dependencies
- **Backend (`uv add`):**
  - `langgraph>=0.2.60`
  - `langgraph-checkpoint-postgres>=2.0`
  - `psycopg[binary,pool]>=3.2`
- **Frontend (`frontend/package.json`):**
  - `react@^19`, `react-dom@^19`, `lucide-react`, `tailwindcss@^4`, `@tailwindcss/vite`
  - Dev: `typescript`, `vite`, `@vitejs/plugin-react`, `@types/react`, `@types/react-dom`

### File Tree
```text
chunk_me/
├── scripts/
│   └── seed_demo.py                 # Seeds 3 curated demo docs (e.g. Technical RFC, API Docs, Dense Paper) across 2 strategies each
├── src/chunk_me/
│   ├── services/
│   │   ├── analyzer.py              # DocumentStructureAnalyzer -> DocumentFeatures (zero full-doc LLM cost)
│   │   └── llm/
│   │       ├── __init__.py
│   │       ├── base.py              # LLMProvider Protocol + ModelSpec + LLMChunk + LLMResult
│   │       └── gemini.py            # GeminiProvider (structured output needed in M4; streaming completed in M5)
│   ├── agents/
│   │   ├── __init__.py
│   │   └── profiler.py              # LangGraph StateGraph + AsyncPostgresSaver + interrupt() HITL
│   ├── schemas/
│   │   └── profiler.py              # DocumentFeatures, ProfilerRecommendation, ApproveIndexRequest
│   └── api/v1/
│       ├── documents.py             # Upload, list, get, delete (session-owned), approve HITL, manual add-index
│       └── indexes.py               # GET /api/v1/indexes/{index_id} status/progress
└── frontend/
    ├── index.html
    ├── package.json
    ├── tsconfig.json                # strict: true
    ├── vite.config.ts               # Proxy /api -> localhost:8000 in dev
    └── src/
        ├── App.tsx                  # Auth gate + 3-pane workbench shell
        ├── api/
        │   ├── client.ts            # Typed fetch wrapper attaching Authorization: Bearer <jwt>
        │   └── types.ts             # Mirrors Pydantic schemas & Discriminated Union ChunkingConfig
        └── components/
            ├── Header.tsx           # Interactive fracturing ChunkMe SVG/CSS logo + mode badge + logout
            ├── LoginGate.tsx        # Passcode / demo-invite gate
            └── left-pane/
                ├── LeftPane.tsx
                ├── DocumentSelector.tsx  # Pre-seeded Demo Docs (read-only badge) + Session Uploads
                ├── UploadDropzone.tsx    # PDF/MD/TXT upload (<=10MB)
                ├── ProfilerCard.tsx      # Extracted structural features + AI recommendation reasoning
                ├── StrategyForm.tsx      # Dynamic polymorphic form switching on ChunkingConfig.strategy
                └── IndexList.tsx         # Ready/Running index badges + "+ Add Strategy" modal/drawer
```

### Core Flows & API Contracts
1. **LangGraph Profiler (`agents/profiler.py`)**:
   - Nodes: `extract_features` -> `recommend_config` (calls `GeminiProvider.generate_structured(..., ProfilerRecommendation)`) -> `human_approval` (calls `langgraph.types.interrupt({"features": ..., "recommended_config": ..., "reasoning": ...})`) -> `enqueue_indexing_job` (creates `DocumentIndex(status="pending")` and schedules background `asyncio.create_task` indexing).
   - Uses `AsyncPostgresSaver` initialized in FastAPI `lifespan` via `AsyncConnectionPool(settings.checkpoint_database_url, kwargs={"autocommit": True, "prepare_threshold": 0})` + `await checkpointer.setup()`.
2. **Endpoints**:
   - `POST /api/v1/documents/upload`: Multipart upload -> `DocumentParser` -> saves `Document(session_id=user.session_id)` -> invokes Profiler graph until `interrupt()` -> returns `document`, `features`, `recommendation`, `thread_id`.
   - `POST /api/v1/documents/{document_id}/approve`: Accepts `ChunkingConfig` (approved or user-edited) -> resumes LangGraph with `Command(resume=approved_config)` -> returns `DocumentIndex` (`pending`/`running`).
   - `POST /api/v1/documents/{document_id}/indexes`: Directly creates/triggers indexing for a 2nd/3rd `ChunkingConfig` on an existing document (blocked for `is_demo` docs unless pre-seeded, or allowed only for user's own session docs).
   - `GET /api/v1/documents`: Lists `is_demo=True` documents + current `session_id` documents with their `DocumentIndex` statuses.
   - `GET /api/v1/indexes/{index_id}`: Polled by UI every ~1s while `status in ("pending", "running")` to show `embedded_chunks / total_chunks`.
3. **Interactive `ChunkMe` Logo**:
   - Custom multi-polygon SVG / CSS grid wordmark that splits into slightly displaced, color-accented "chunks" with subtle vector-coordinate / token micro-badges on hover (`prefers-reduced-motion` respected).

### Verification Steps & Definition of Done
1. Backend: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest` (including mocked-LLM LangGraph `interrupt()` + `Command(resume=...)` test).
2. Demo seed: `uv run python scripts/seed_demo.py` populates 3 demo docs across 2 strategies idempotently.
3. Frontend: `cd frontend && npm run build` (`tsc -b && vite build`) succeeds with 0 TypeScript errors.
4. Manual verification: log in with passcode, inspect pre-seeded demo docs, upload a sample `.md`/`.pdf`, inspect Profiler recommendation, edit a chunk parameter, click Approve & Index, and watch progress transition to `ready`.
5. Append Milestone 4 entry to `DEV_LOG.md`.

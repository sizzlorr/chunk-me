---
title: ChunkMe Workbench
emoji: 🧩
colorFrom: cyan
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# ChunkMe — Adaptive RAG & Model Arena Workbench

ChunkMe is an end-to-end Adaptive RAG & Model Arena Workbench built to inspect, compare, and evaluate how document chunking strategies, hybrid retrieval + reranking, and LLM providers impact answer quality, latency, and cost.

## Architecture & Stack
- **Backend:** Python 3.12+, FastAPI, SQLAlchemy 2.0 (`asyncpg`), Alembic, PostgreSQL + `pgvector` + `tsvector` Hybrid RRF, LangGraph (`AsyncPostgresSaver` HITL Profiler).
- **Embeddings & Reranking:** `gemini-embedding-001` (768 dimensions) + local ONNX `flashrank` (`ms-marco-MiniLM-L-12-v2`).
- **LLM Providers:** Native Gemini (`google-genai`) & OpenRouter (`openai.AsyncOpenAI`) side-by-side SSE Arena streaming.
- **Frontend:** Vite + React 19 + TypeScript (`strict: true`) + Tailwind CSS v4.

## Local Development
```bash
# Run backend + served frontend locally
uv run uvicorn chunk_me.main:create_app --factory --reload --port 8000

# Run static checks & test suite
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -v

# Build frontend
cd frontend && npm run build

# Build & run single-container production image
docker build -t chunk-me:prod .
docker run --rm -p 7860:7860 --env-file .env.prod chunk-me:prod
```

## Documentation
- [docs/SPEC.md](docs/SPEC.md) — System specification & locked-in contracts
- [docs/PLAN.md](docs/PLAN.md) — Milestone implementation plan
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — Production $0/mo deployment guide (Neon, Upstash, HF Spaces, Render)
- [docs/DEV_LOG.md](docs/DEV_LOG.md) — Milestone architecture log & reflections
- [ENGINEERING_CHALLENGES.md](docs/ENGINEERING_CHALLENGES.md) — Real-world RAG failure modes & production post-mortems
- [AGENTS.md](AGENTS.md) — Engineering standards & workflow rules
